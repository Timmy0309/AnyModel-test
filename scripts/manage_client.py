#!/usr/bin/env python3
"""Create/revoke a separate UUID; keep client artifacts private. Restart Xray afterwards."""
import argparse
import json
from pathlib import Path
import re
import uuid

import configure


def change(identity, action, name):
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
        raise ValueError("Name must be 1-32 lowercase ASCII letters, digits, _ or -, starting with a letter")
    result = dict(identity)
    clients = dict(result.get("additional_clients", {}))
    if action == "create":
        clients.setdefault(name, str(uuid.uuid4()))
    else:
        clients.pop(name, None)
    result["additional_clients"] = clients
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("create", "revoke"))
    parser.add_argument("name")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    private = root / ".private"
    server = json.loads((private / "server.json").read_text())
    client = json.loads((private / "client.json").read_text())
    identity = json.loads((private / "identity.json").read_text())
    updated = change(identity, args.action, args.name)
    outbound = client["outbounds"][0]
    destination = outbound["settings"]["vnext"][0]
    flow = destination["users"][0].get("flow", "")
    sni = outbound["streamSettings"]["realitySettings"]["serverName"]
    # Render and validate all data before replacing persistent identity.
    rendered = configure.server_config(updated, sni, flow)
    rendered["inbounds"][0]["listen"] = server["inbounds"][0]["listen"]
    configure.write_private(private / "identity.json", configure.json_text(updated))
    configure.write_private(private / "server.json", configure.json_text(rendered), mode=0o644)
    folder = private / "clients"
    if args.action == "create":
        credentials = dict(updated, uuid=updated["additional_clients"][args.name])
        configure.write_private(folder / (args.name + ".json"), configure.json_text(configure.client_config(
            credentials, destination["address"], sni, destination["port"], 1080, flow)))
        configure.write_private(folder / (args.name + ".txt"), configure.client_uri(
            credentials, destination["address"], sni, destination["port"], flow))
    else:
        for suffix in (".json", ".txt"):
            (folder / (args.name + suffix)).unlink(missing_ok=True)
    print("Private client state updated. Validate configuration and recreate Xray to apply; credentials were not printed.")


if __name__ == "__main__":
    main()
