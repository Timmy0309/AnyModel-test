#!/usr/bin/env python3
"""Local Docker integration check; this is not a Russian-network benchmark."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

import configure


ROOT = Path(__file__).resolve().parents[1]


def command(args, check=True, timeout=60):
    return subprocess.run(args, check=check, capture_output=True, text=True, timeout=timeout)


def main():
    image = json.loads((ROOT / "config" / "versions.json").read_text(encoding="utf-8"))["xray_image"]
    client_path = ROOT / ".private" / "client.json"
    server_path = ROOT / ".private" / "server.json"
    if not client_path.exists() or not server_path.exists():
        raise RuntimeError("Run configure.py first with a checked target")
    curl = shutil.which("curl.exe" if os.name == "nt" else "curl")
    if not curl:
        raise RuntimeError("curl is required for this check")
    task_name = "anymodel-smoke-" + uuid.uuid4().hex[:10]
    server_name = task_name + "-server"
    client_name = task_name + "-client"
    bad_name = task_name + "-invalid"
    created = []
    network_created = False
    result = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "local Docker integration, not a field measurement from Russia",
        "image": image,
        "checks": {},
    }
    try:
        command(["docker", "network", "create", task_name])
        network_created = True

        def start(name, config_path, publish=False):
            args = [
                "docker", "run", "--detach", "--name", name, "--network", task_name,
                "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
                "--user", "65532:65532", "--memory", "256m", "--pids-limit", "128",
                "--sysctl", "net.ipv4.ip_unprivileged_port_start=0",
                "--mount", f"type=bind,source={config_path},target=/etc/xray/config.json,readonly",
            ]
            if publish:
                args += ["--publish", "127.0.0.1::1080/tcp"]
            created.append(name)
            command(args + [image, "run", "-config", "/etc/xray/config.json"])

        def request(name, destination):
            inspection = json.loads(command(["docker", "inspect", name]).stdout)[0]
            local_port = inspection["NetworkSettings"]["Ports"]["1080/tcp"][0]["HostPort"]
            return command([
                curl, "--silent", "--show-error", "--fail", "--max-time", "20",
                "--retry", "2", "--retry-connrefused", "--retry-delay", "1",
                "--proxy", f"socks5h://127.0.0.1:{local_port}", "--noproxy", "",
                "--output", os.devnull, "--write-out", "%{http_code}", destination,
            ], check=False, timeout=70)

        start(server_name, server_path)
        client = json.loads(client_path.read_text(encoding="utf-8"))
        client["inbounds"][0]["listen"] = "0.0.0.0"
        client["inbounds"][0]["port"] = 1080
        client["outbounds"][0]["settings"]["vnext"][0]["address"] = server_name
        client["outbounds"][0]["settings"]["vnext"][0]["port"] = 443
        smoke_client = ROOT / ".private" / "smoke-client.json"
        configure.write_private(smoke_client, configure.json_text(client), mode=0o644)
        start(client_name, smoke_client, publish=True)
        response = request(client_name, "https://example.com/")
        if response.returncode != 0 or response.stdout.strip() != "200":
            raise RuntimeError("HTTPS through the local tunnel failed; inspect network/target and retry")
        result["checks"]["https_through_tunnel"] = "passed"

        client["outbounds"][0]["settings"]["vnext"][0]["users"][0]["id"] = str(uuid.uuid4())
        bad_client = ROOT / ".private" / "smoke-invalid-client.json"
        configure.write_private(bad_client, configure.json_text(client), mode=0o644)
        start(bad_name, bad_client, publish=True)
        rejected = request(bad_name, "https://example.com/")
        if rejected.returncode == 0:
            raise RuntimeError("A client with an invalid UUID unexpectedly received a response")
        # A failed request alone is insufficient: confirm the same path still works
        # with the valid credential after the negative test.
        recovered = request(client_name, "https://example.com/")
        if recovered.returncode != 0 or recovered.stdout.strip() != "200":
            raise RuntimeError("Valid control failed after the invalid-credential test")
        result["checks"]["invalid_uuid_rejected_with_valid_control"] = "passed"

        (ROOT / "results").mkdir(exist_ok=True)
        (ROOT / "results" / "local-validation.json").write_text(configure.json_text(result), encoding="utf-8")
        print("PASS: HTTPS traversed the local tunnel; invalid UUID failed; valid control passed.")
        print("Recorded in results/local-validation.json. No field benchmark was performed.")
    finally:
        for name in reversed(created):
            command(["docker", "rm", "--force", name], check=False)
        if network_created:
            command(["docker", "network", "rm", task_name], check=False)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Smoke test failed: {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(1)
