#!/usr/bin/env python3
"""Generate persistent REALITY credentials and client/server configuration."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
from urllib.parse import quote, urlencode
import uuid


ROOT = Path(__file__).resolve().parents[1]
FLOW = "xtls-rprx-vision"
PRIVATE_NETWORKS = [
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
    "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
    "224.0.0.0/4", "240.0.0.0/4", "::/128", "::1/128",
    "fc00::/7", "fe80::/10", "ff00::/8",
]


def write_private(path, content, mode=0o600):
    """Replace a file atomically; directories containing secrets are mode 0700."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".writing-")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=4) + "\n"


def host(value):
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        if len(value) <= 253 and re.fullmatch(
            r"(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*"
            r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", value
        ):
            return value.lower()
    raise argparse.ArgumentTypeError("Expected an IP address or DNS hostname")


def port(value):
    number = int(value)
    if not 1 <= number <= 65535:
        raise argparse.ArgumentTypeError("Port must be between 1 and 65535")
    return number


def parse_keypair(output):
    fields = {}
    for line in output.splitlines():
        label, separator, value = line.partition(":")
        if separator:
            fields[label.strip().lower().replace(" ", "")] = value.strip()
    private = fields.get("privatekey") or fields.get("privatekey(base64)")
    public = fields.get("password(publickey)") or fields.get("password") or fields.get("publickey")
    if not all(value and re.fullmatch(r"[A-Za-z0-9_-]{43}", value) for value in (private, public)):
        raise ValueError("Unrecognized xray x25519 output; key material was not printed")
    return private, public


def identity(root, image):
    directory = root / ".private"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    path = directory / "identity.json"
    if path.exists():
        value = json.loads(path.read_text(encoding="utf-8"))
        uuid.UUID(value["uuid"])
        if not re.fullmatch(r"[0-9a-f]{16}", value["short_id"]):
            raise ValueError("Invalid stored short ID; refusing to rotate credentials automatically")
        for field in ("private_key", "public_key"):
            if not re.fullmatch(r"[A-Za-z0-9_-]{43}", value[field]):
                raise ValueError("Invalid stored key; refusing to rotate credentials automatically")
        for name, identifier in value.get("additional_clients", {}).items():
            if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
                raise ValueError("Invalid stored client name")
            uuid.UUID(identifier)
        return value
    result = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", image, "x25519"],
        capture_output=True, text=True, check=True, timeout=180,
    )
    private, public = parse_keypair(result.stdout)
    value = {
        "uuid": str(uuid.uuid4()),
        "short_id": secrets.token_hex(8),
        "private_key": private,
        "public_key": public,
    }
    write_private(path, json_text(value))
    return value


def server_config(credentials, sni, flow=FLOW):
    return {
        "log": {"loglevel": "warning", "access": "none"},
        "inbounds": [{
            "tag": "reality-in",
            "listen": "0.0.0.0",
            "port": 443,
            "protocol": "vless",
            "settings": {
                "clients": [{"id": value, **({"flow": flow} if flow else {})} for value in
                            [credentials["uuid"], *credentials.get("additional_clients", {}).values()]],
                "decryption": "none",
            },
            "streamSettings": {
                "network": "raw",
                "security": "reality",
                "realitySettings": {
                    "show": False,
                    "target": f"{sni}:443",
                    "serverNames": [sni],
                    "privateKey": credentials["private_key"],
                    "shortIds": [credentials["short_id"]],
                },
            },
        }],
        "outbounds": [
            {"tag": "direct", "protocol": "freedom"},
            {"tag": "blocked", "protocol": "blackhole"},
        ],
        "routing": {
            "domainStrategy": "IPIfNonMatch",
            "rules": [{"type": "field", "ip": PRIVATE_NETWORKS, "outboundTag": "blocked"}],
        },
    }


def client_config(credentials, address, sni, public_port, socks_port, flow=FLOW):
    return {
        "log": {"loglevel": "warning", "access": "none"},
        "inbounds": [{
            "listen": "127.0.0.1", "port": socks_port, "protocol": "socks",
            "settings": {"auth": "noauth", "udp": False},
        }],
        "outbounds": [{
            "protocol": "vless",
            "settings": {"vnext": [{
                "address": address, "port": public_port,
                "users": [{"id": credentials["uuid"], "encryption": "none", **({"flow": flow} if flow else {})}],
            }]},
            "streamSettings": {
                "network": "raw", "security": "reality",
                "realitySettings": {
                    "serverName": sni, "fingerprint": "chrome",
                    "password": credentials["public_key"], "shortId": credentials["short_id"],
                },
            },
        }],
    }


def client_uri(credentials, address, sni, public_port, flow=FLOW):
    authority = f"[{address}]" if ":" in address else address
    query = urlencode({
        "encryption": "none", "security": "reality", "type": "tcp", **({"flow": flow} if flow else {}),
        "sni": sni, "fp": "chrome", "pbk": credentials["public_key"], "sid": credentials["short_id"],
    })
    return f"vless://{credentials['uuid']}@{authority}:{public_port}?{query}#{quote('AnyModel-test')}\n"


def configure(root, args):
    versions = json.loads((root / "config" / "versions.json").read_text(encoding="utf-8"))
    image = versions["xray_image"]
    credentials = identity(root, image)
    directory = root / ".private"
    # Docker mounts the file itself. Host access is protected by the 0700 parent;
    # 0644 permits the unprivileged container UID 65532 to read the mounted file.
    flow = FLOW if getattr(args, "flow", "vision") == "vision" else ""
    write_private(directory / "server.json", json_text(server_config(credentials, args.sni, flow)), mode=0o644)
    write_private(directory / "client.json", json_text(client_config(
        credentials, args.address, args.sni, args.port, args.socks_port, flow,
    )))
    write_private(directory / "client-uri.txt", client_uri(credentials, args.address, args.sni, args.port, flow))
    write_private(root / ".env", (
        f"XRAY_IMAGE={image}\nLISTEN_ADDRESS={args.listen_address}\nPUBLIC_PORT={args.port}\n"
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--address", type=host, required=True, help="Public VPS address")
    parser.add_argument("--sni", type=host, required=True, help="Previously checked TLS target hostname")
    parser.add_argument("--port", type=port, default=443)
    parser.add_argument("--socks-port", type=port, default=1080)
    parser.add_argument("--flow", choices=("vision", "none"), default="vision")
    parser.add_argument("--listen-address", type=ipaddress.ip_address, default=ipaddress.ip_address("0.0.0.0"))
    args = parser.parse_args()
    try:
        ipaddress.ip_address(args.sni)
    except ValueError:
        pass
    else:
        parser.error("--sni must be a DNS name, not an IP address")
    if args.listen_address.version != 4:
        parser.error("This deployment publishes IPv4; --listen-address must be IPv4")
    try:
        configure(ROOT, args)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        # Captured docker output and credential values must not enter logs.
        parser.exit(1, f"Configuration failed ({type(error).__name__}). Existing credentials were preserved.\n")
    print("Created .private/server.json, client.json and client-uri.txt; credentials were not printed.")
    print("Re-running preserves identity.json. Validate the configuration before starting the service.")


if __name__ == "__main__":
    main()
