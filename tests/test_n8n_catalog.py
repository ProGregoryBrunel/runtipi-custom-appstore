import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("n8n_catalog", Path(__file__).resolve().parents[1] / "scripts/n8n_catalog.py")
catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(catalog)


class TestN8nCatalog(unittest.TestCase):
    def test_stable_heading(self):
        self.assertEqual(catalog.stable_version({"tag_name": "stable", "body": "## 3.4.2 (2026-12-02)\n### Fixes\n## 3.5.0"}), "3.4.2")

    def test_refuse_beta_or_unknown(self):
        for release in [
            {"tag_name": "next", "body": "## 3.4.3"},
            {"tag_name": "stable", "prerelease": True, "body": "## 3.4.3"},
            {"tag_name": "stable", "draft": True, "body": "## 3.4.3"},
            {"tag_name": "stable", "body": "## 3.4.3-beta.1"},
        ]:
            with self.assertRaises(ValueError):
                catalog.stable_version(release)

    def test_policy(self):
        for candidate, allowed in [("3.4.3", True), ("3.5.0", True), ("4.0.0", False), ("3.4.1", False), ("3.4.2", False)]:
            self.assertEqual(catalog.permitted("3.4.2", candidate), allowed)

    def test_pin(self):
        pin = "n8nio/n8n:3.4.3@sha256:" + "a" * 64
        catalog.validate_pin(pin, "3.4.3")
        with self.assertRaises(ValueError):
            catalog.validate_pin(pin, "3.4.2")
        with self.assertRaises(ValueError):
            catalog.validate_pin(pin.replace("n8nio/n8n", "other/image"), "3.4.3")

    def test_repository_pins(self):
        config, _ = catalog.load_catalog()
        self.assertGreaterEqual(config["tipi_version"], 1)


if __name__ == "__main__":
    unittest.main()
