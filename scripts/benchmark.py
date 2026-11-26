"""Client benchmark over an existing SOCKS proxy; endpoint is separately managed."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import subprocess
import time
import socket
import ssl
import http.client
import threading
from urllib.parse import urlsplit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--proxy", default="")
    parser.add_argument("--output", required=True)
    parser.add_argument("--upload-file", required=True)
    parser.add_argument("--seconds", type=int, default=10)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--streams", type=int, nargs="+", default=[1, 4, 16])
    parser.add_argument("--insecure", action="store_true", help="Only for a controlled self-signed test endpoint")
    parser.add_argument("--keepalive", action="store_true")
    parser.add_argument("--idle-requests", type=int, default=50)
    parser.add_argument("--payload-bytes", type=int, default=4194304)
    parser.add_argument("--phase-byte-budget", type=int, default=0)
    args = parser.parse_args()
    token = Path(args.token_file).read_text().strip()
    # Authentication is passed via stdin, not a process command line.
    config = 'header = "Authorization: Bearer ' + token + '"\n'
    base = ["curl.exe", "--config", "-", "--silent", "--show-error", "--fail",
            "--max-time", "15", "--header", "Expect:", "--proxy", args.proxy, "--noproxy", "",
            "--output", "NUL", "--write-out", "%{size_download} %{size_upload} %{time_total}"]
    if args.insecure:
        base.append("--insecure")
    local = threading.local()
    target = urlsplit(args.endpoint)
    payload = Path(args.upload_file).read_bytes()[:args.payload_bytes]
    if not payload or args.payload_bytes > 4194304 or args.payload_bytes < 1:
        parser.error("payload must contain 1..4194304 bytes")
    if args.seconds < 1 or args.repeats < 1 or args.idle_requests < 1 or any(stream < 1 for stream in args.streams):
        parser.error("duration, repeats, latency requests and streams must be positive")
    if args.phase_byte_budget < 0 or 0 < args.phase_byte_budget < len(payload):
        parser.error("phase byte budget must be zero or at least one payload")
    if args.phase_byte_budget and not args.keepalive:
        parser.error("byte budget requires --keepalive")

    def receive(sock, length):
        value = b""
        while len(value) < length:
            part = sock.recv(length - len(value))
            if not part:
                raise ConnectionError("SOCKS connection closed")
            value += part
        return value

    def persistent(kind):
        started = time.monotonic()
        size = 0
        stage = "connect"
        try:
            if not getattr(local, "connection", None):
                port = target.port or (443 if target.scheme == "https" else 80)
                if args.proxy:
                    proxy = urlsplit(args.proxy)
                    sock = socket.create_connection((proxy.hostname, proxy.port), timeout=10)
                    sock.sendall(b"\x05\x01\x00")
                    if receive(sock, 2) != b"\x05\x00":
                        raise ConnectionError("SOCKS authentication rejected")
                    host = target.hostname.encode("idna")
                    sock.sendall(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + port.to_bytes(2, "big"))
                    reply = receive(sock, 4)
                    if reply[1] != 0:
                        raise ConnectionError("SOCKS destination rejected")
                    reply_size = {1: 4, 4: 16}.get(reply[3])
                    if reply_size is None:
                        reply_size = receive(sock, 1)[0]
                    receive(sock, reply_size + 2)
                else:
                    sock = socket.create_connection((target.hostname, port), timeout=10)
                if target.scheme == "https":
                    stage = "tls"
                    context = ssl._create_unverified_context() if args.insecure else ssl.create_default_context()
                    sock = context.wrap_socket(sock, server_hostname=target.hostname)
                connection = http.client.HTTPConnection(target.hostname, port, timeout=10)
                connection.sock = sock
                local.connection = connection
            connection = local.connection
            stage = "send_request"
            path = "/download?bytes=" + str(len(payload)) if kind == "download" else "/" + kind
            connection.request("POST" if kind == "upload" else "GET", path,
                               body=payload if kind == "upload" else None,
                               headers={"Authorization": "Bearer " + token})
            stage = "response_headers"
            response = connection.getresponse()
            stage = "response_body"
            size = 0
            while chunk := response.read1(65536):
                size += len(chunk)
            if response.status != 200:
                raise ConnectionError("HTTP status " + str(response.status))
            return {"ok": True, "download": size, "upload": len(payload) if kind == "upload" else 0,
                    "seconds": time.monotonic() - started}
        except (OSError, http.client.HTTPException) as error:
            if getattr(local, "connection", None):
                local.connection.close()
                local.connection = None
            return {"ok": False, "diagnostic": type(error).__name__, "stage": stage, "partial_download_bytes": size}

    def request(kind):
        if args.keepalive:
            return persistent(kind)
        extra = ["--data-binary", "@" + args.upload_file] if kind == "upload" else []
        result = subprocess.run(base + extra + [args.endpoint + "/" + kind],
                                input=config, capture_output=True, text=True, timeout=20)
        values = result.stdout.split()
        if result.returncode or len(values) != 3:
            return {"ok": False, "curl_exit": result.returncode, "diagnostic": result.stderr.strip()[:200]}
        return {"ok": True, "download": int(float(values[0])),
                "upload": int(float(values[1])), "seconds": float(values[2])}

    def latency(values):
        successful = sorted(v["seconds"] * 1000 for v in values if v["ok"])
        return {"requests": len(values), "errors": sum(not v["ok"] for v in values),
                "p50_ms": statistics.median(successful) if successful else None,
                "p95_ms": successful[min(len(successful) - 1, int(len(successful) * .95))] if successful else None}

    idle = []
    for _ in range(args.idle_requests):
        idle.append(request("ping"))
        if len(idle) >= 3 and all(not value["ok"] for value in idle[-3:]):
            raise RuntimeError("Endpoint latency checks failed: " + repr(idle[-1]))
    results = {"started_utc": datetime.now(timezone.utc).isoformat(),
               "mode": "socks" if args.proxy else "direct", "endpoint": args.endpoint,
               "connection_reuse": args.keepalive,
               "complete": False,
               "payload_bytes": len(payload), "phase_seconds_target": args.seconds,
               "phase_byte_budget": args.phase_byte_budget,
               "idle_http_request_latency": latency(idle), "phases": []}
    for kind in ("download", "upload"):
        for streams in args.streams:
            for repeat in range(args.repeats):
                start = time.monotonic()
                deadline = start + args.seconds
                budget_lock = threading.Lock()
                remaining = args.phase_byte_budget
                phase_done = threading.Event()

                def worker():
                    nonlocal remaining
                    values = []
                    while time.monotonic() < deadline:
                        if args.phase_byte_budget:
                            with budget_lock:
                                if remaining < len(payload):
                                    break
                                remaining -= len(payload)
                        values.append(request(kind))
                    return values

                def probe():
                    values = []
                    while time.monotonic() < deadline and not phase_done.is_set():
                        values.append(request("ping"))
                        time.sleep(.2)
                    return values

                with ThreadPoolExecutor(max_workers=streams + 1) as pool:
                    probes = pool.submit(probe)
                    jobs = [pool.submit(worker) for _ in range(streams)]
                    transfers = [value for job in jobs for value in job.result()]
                    phase_done.set()
                    loaded_latency = probes.result()
                elapsed = time.monotonic() - start
                total = sum(v[kind] for v in transfers if v["ok"])
                phase = {"direction": kind, "streams": streams, "repeat": repeat + 1,
                         "finished_utc": datetime.now(timezone.utc).isoformat(),
                         "elapsed_seconds": elapsed, "bytes": total, "mbps": total * 8 / elapsed / 1e6,
                         "start_utc": datetime.fromtimestamp(time.time() - elapsed, timezone.utc).isoformat(),
                         "requests": len(transfers), "errors": sum(not v["ok"] for v in transfers),
                         "failures": [v for v in transfers if not v["ok"]],
                         "loaded_http_request_latency": latency(loaded_latency)}
                results["phases"].append(phase)
                Path(args.output).write_text(json.dumps(results, indent=4) + "\n", encoding="utf-8")
                print(f"{kind} streams={streams} repeat={repeat + 1}: {phase['mbps']:.2f} Mbps, errors={phase['errors']}", flush=True)
                time.sleep(1)
    results["complete"] = True
    Path(args.output).write_text(json.dumps(results, indent=4) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
