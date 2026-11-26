import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("configure", ROOT / "scripts" / "configure.py")
configure = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(configure)


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.credentials = {
            "uuid": "6d552c85-03bb-4f5d-bb7b-5e6dd766a538",
            "short_id": "0123456789abcdef",
            "private_key": "A" * 43,
            "public_key": "B" * 43,
        }

    def test_real_key_output_format(self):
        private, public = configure.parse_keypair(
            f"PrivateKey: {'A' * 43}\nPassword (PublicKey): {'B' * 43}\nHash32: ignored\n"
        )
        self.assertEqual(private, "A" * 43)
        self.assertEqual(public, "B" * 43)

    def test_invalid_key_output_does_not_repeat_secrets(self):
        with self.assertRaises(ValueError) as caught:
            configure.parse_keypair("unexpected SECRET_MATERIAL")
        self.assertNotIn("SECRET_MATERIAL", str(caught.exception))

    def test_existing_identity_is_preserved_without_running_docker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            configure.write_private(root / ".private" / "identity.json", configure.json_text(self.credentials))
            with patch.object(configure.subprocess, "run") as run:
                first = configure.identity(root, "unused")
                second = configure.identity(root, "unused")
            self.assertEqual(first, second)
            self.assertEqual(first, self.credentials)
            run.assert_not_called()

    def test_broken_identity_does_not_silently_rotate(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            configure.write_private(root / ".private" / "identity.json", "{}\n")
            with patch.object(configure.subprocess, "run") as run:
                with self.assertRaises(KeyError):
                    configure.identity(root, "unused")
            run.assert_not_called()

    def test_docker_failure_does_not_create_partial_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            failure = subprocess.CalledProcessError(1, ["docker"], output="sensitive")
            with patch.object(configure.subprocess, "run", side_effect=failure):
                with self.assertRaises(subprocess.CalledProcessError):
                    configure.identity(root, "unused")
            self.assertFalse((root / ".private" / "identity.json").exists())

    def test_clients_never_receive_server_private_key(self):
        config = configure.client_config(self.credentials, "203.0.113.10", "example.com", 443, 1080)
        uri = configure.client_uri(self.credentials, "203.0.113.10", "example.com", 443)
        self.assertNotIn(self.credentials["private_key"], json.dumps(config) + uri)
        self.assertEqual(config["inbounds"][0]["listen"], "127.0.0.1")

    def test_ipv6_uri_and_compatibility_fields(self):
        uri = configure.client_uri(self.credentials, "2001:db8::1", "example.com", 443).strip()
        parsed = urlsplit(uri)
        self.assertEqual(parsed.hostname, "2001:db8::1")
        self.assertEqual(parsed.port, 443)
        query = parse_qs(parsed.query)
        self.assertEqual(query["pbk"], [self.credentials["public_key"]])
        self.assertEqual(query["flow"], [configure.FLOW])
        self.assertEqual(query["type"], ["tcp"])

    def test_rejects_env_injection_and_invalid_port(self):
        with self.assertRaises(argparse.ArgumentTypeError):
            configure.host("example.com\nXRAY_IMAGE=malicious")
        with self.assertRaises(argparse.ArgumentTypeError):
            configure.port("65536")

    def test_server_blocks_private_destinations(self):
        config = configure.server_config(self.credentials, "example.com")
        rule = config["routing"]["rules"][0]
        self.assertIn("127.0.0.0/8", rule["ip"])
        self.assertIn("169.254.0.0/16", rule["ip"])
        self.assertEqual(rule["outboundTag"], "blocked")

    def test_regeneration_preserves_reviewer_uuid(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            credentials = dict(self.credentials, additional_clients={"reviewer": "fb96c92c-2bbc-4e32-a175-f6b745dc00ed"})
            configure.write_private(root / ".private/identity.json", configure.json_text(credentials))
            (root / "config").mkdir()
            (root / "config/versions.json").write_text('{"xray_image":"unused"}')
            args = argparse.Namespace(address="203.0.113.10", sni="example.com", port=443,
                                      socks_port=1080, listen_address="127.0.0.1", flow="vision")
            configure.configure(root, args)
            configure.configure(root, args)
            server = json.loads((root / ".private/server.json").read_text())
            identifiers = [client["id"] for client in server["inbounds"][0]["settings"]["clients"]]
            self.assertEqual(identifiers, [credentials["uuid"], credentials["additional_clients"]["reviewer"]])


if __name__ == "__main__":
    unittest.main()
