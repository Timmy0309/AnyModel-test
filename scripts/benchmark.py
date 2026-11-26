"""Client benchmark over an existing SOCKS proxy; endpoint is separately managed."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import subprocess
import time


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
    args = parser.parse_args()
    token = Path(args.token_file).read_text().strip()
    # Authentication is passed via stdin, not a process command line.
    config = 'header = "Authorization: Bearer ' + token + '"\n'
    base = ["curl.exe", "--config", "-", "--silent", "--show-error", "--fail",
            "--max-time", "15", "--header", "Expect:", "--proxy", args.proxy, "--noproxy", "",
            "--output", "NUL", "--write-out", "%{size_download} %{size_upload} %{time_total}"]
    if args.insecure:
        base.append("--insecure")

    def request(kind):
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
    for _ in range(50):
        idle.append(request("ping"))
        if len(idle) >= 3 and all(not value["ok"] for value in idle[-3:]):
            raise RuntimeError("Endpoint latency checks failed: " + repr(idle[-1]))
    results = {"started_utc": datetime.now(timezone.utc).isoformat(),
               "mode": "socks" if args.proxy else "direct", "endpoint": args.endpoint,
               "payload_bytes": 4194304, "phase_seconds_target": args.seconds,
               "idle_http_request_latency": latency(idle), "phases": []}
    for kind in ("download", "upload"):
        for streams in args.streams:
            for repeat in range(args.repeats):
                start = time.monotonic()
                deadline = start + args.seconds

                def worker():
                    values = []
                    while time.monotonic() < deadline:
                        values.append(request(kind))
                    return values

                def probe():
                    values = []
                    while time.monotonic() < deadline:
                        values.append(request("ping"))
                        time.sleep(.2)
                    return values

                with ThreadPoolExecutor(max_workers=streams + 1) as pool:
                    probes = pool.submit(probe)
                    jobs = [pool.submit(worker) for _ in range(streams)]
                    transfers = [value for job in jobs for value in job.result()]
                    loaded_latency = probes.result()
                elapsed = time.monotonic() - start
                total = sum(v[kind] for v in transfers if v["ok"])
                phase = {"direction": kind, "streams": streams, "repeat": repeat + 1,
                         "finished_utc": datetime.now(timezone.utc).isoformat(),
                         "elapsed_seconds": elapsed, "bytes": total, "mbps": total * 8 / elapsed / 1e6,
                         "requests": len(transfers), "errors": sum(not v["ok"] for v in transfers),
                         "loaded_http_request_latency": latency(loaded_latency)}
                results["phases"].append(phase)
                Path(args.output).write_text(json.dumps(results, indent=4) + "\n", encoding="utf-8")
                print(f"{kind} streams={streams} repeat={repeat + 1}: {phase['mbps']:.2f} Mbps, errors={phase['errors']}", flush=True)
                time.sleep(1)


if __name__ == "__main__":
    main()
