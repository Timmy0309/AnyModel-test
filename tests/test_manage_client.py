import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import manage_client
import configure


class ClientTests(unittest.TestCase):
    def test_idempotent_creation_and_separate_revocation(self):
        initial = {"uuid": "6d552c85-03bb-4f5d-bb7b-5e6dd766a538"}
        first = manage_client.change(initial, "create", "reviewer")
        second = manage_client.change(first, "create", "reviewer")
        self.assertEqual(first, second)
        self.assertNotEqual(first["uuid"], first["additional_clients"]["reviewer"])
        revoked = manage_client.change(second, "revoke", "reviewer")
        self.assertEqual(revoked["uuid"], initial["uuid"])
        self.assertEqual(revoked["additional_clients"], {})
        self.assertNotIn("additional_clients", initial)

    def test_reject_path_traversal(self):
        with self.assertRaises(ValueError):
            manage_client.change({}, "create", "../identity")

    def test_additional_clients_rendered_without_vision(self):
        credentials = {"uuid": "one", "additional_clients": {"reviewer": "two"}, "private_key": "synthetic", "short_id": "00"}
        result = configure.server_config(credentials, "example.com", "")
        self.assertEqual(result["inbounds"][0]["settings"]["clients"], [{"id": "one"}, {"id": "two"}])


if __name__ == "__main__":
    unittest.main()
