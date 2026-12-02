import importlib.util
from pathlib import Path
import unittest
import json
from tempfile import TemporaryDirectory
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("n8n_catalog", Path(__file__).resolve().parents[1] / "scripts/n8n_catalog.py")
catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(catalog)


class TestN8nCatalog(unittest.TestCase):
    def test_stable_package_version(self):
        self.assertEqual(catalog.stable_version({"tag_name": "stable"}, {"version": "3.4.2"}), "3.4.2")

    def test_refuse_beta_or_unknown(self):
        for release, package in [
            ({"tag_name": "next"}, {"version": "3.4.3"}),
            ({"tag_name": "stable", "prerelease": True}, {"version": "3.4.3"}),
            ({"tag_name": "stable", "draft": True}, {"version": "3.4.3"}),
            ({"tag_name": "stable"}, {"version": "3.4.3-beta.1"}),
            ({"tag_name": "stable"}, {}),
        ]:
            with self.assertRaises(ValueError):
                catalog.stable_version(release, package)

    def test_official_stable_requires_matching_commit(self):
        import base64
        sha = "a" * 40
        encoded = base64.b64encode(b'{"version":"3.4.3"}').decode()
        def response(path):
            if path == "releases/tags/stable":
                return {"tag_name": "stable"}
            if path == "releases/tags/n8n%403.4.3":
                return {"tag_name":"n8n@3.4.3","draft":False,"prerelease":False}
            if path == "contents/package.json?ref=" + sha:
                return {"encoding":"base64","content":encoded}
            raise AssertionError(path)
        with patch.object(catalog,"request_json",side_effect=response), patch.object(catalog,"commit_sha",side_effect=[sha,sha,sha]):
            self.assertEqual(catalog.official_stable(),"3.4.3")
        with patch.object(catalog,"request_json",side_effect=response), patch.object(catalog,"commit_sha",side_effect=[sha,"b"*40]):
            with self.assertRaises(ValueError):
                catalog.official_stable()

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


    def test_apply_updates_only_version_revision_and_pin(self):
        current = {"available": True, "version": "3.4.2", "tipi_version": 1, "id": "n8n"}
        old = "n8nio/n8n:3.4.2@sha256:" + "a" * 64
        new = "n8nio/n8n:3.4.3@sha256:" + "b" * 64
        compose = "services:\n  n8n:\n    image: " + old + "\n  db:\n    image: postgres:17.12-alpine@sha256:" + "c"*64 + "\n"
        with TemporaryDirectory() as temp:
            config_path, compose_path = Path(temp)/"config.json", Path(temp)/"docker-compose.yml"
            config_path.write_text(json.dumps(current))
            compose_path.write_text(compose)
            with patch.object(catalog, "CONFIG", config_path), patch.object(catalog, "COMPOSE", compose_path), patch.object(catalog, "official_stable", return_value="3.4.3"):
                catalog.apply("3.4.3", new)
                self.assertEqual(json.loads(config_path.read_text()), {**current, "version":"3.4.3", "tipi_version":2})
                self.assertEqual(compose_path.read_text(), compose.replace(old,new))
                with self.assertRaises(ValueError):
                    catalog.apply("3.4.3", new)

    def test_apply_refuses_disabled_catalog_and_major_change(self):
        old = "n8nio/n8n:3.4.2@sha256:" + "a" * 64
        for enabled, target in [(False,"3.4.3"),(True,"4.0.0"),(True,"3.4.1")]:
            with TemporaryDirectory() as temp:
                config_path, compose_path = Path(temp)/"config.json", Path(temp)/"docker-compose.yml"
                initial = json.dumps({"available":enabled,"version":"3.4.2","tipi_version":1})
                compose = "services:\n  n8n:\n    image: "+old+"\n"
                config_path.write_text(initial)
                compose_path.write_text(compose)
                with patch.object(catalog,"CONFIG",config_path), patch.object(catalog,"COMPOSE",compose_path), patch.object(catalog,"official_stable") as upstream:
                    with self.assertRaises(ValueError):
                        catalog.apply(target,"n8nio/n8n:"+target+"@sha256:"+"b"*64)
                    upstream.assert_not_called()
                self.assertEqual(config_path.read_text(),initial)
                self.assertEqual(compose_path.read_text(),compose)


if __name__ == "__main__":
    unittest.main()
