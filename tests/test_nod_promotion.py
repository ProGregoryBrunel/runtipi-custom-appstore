import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from prepare_nod_update import prepare, SERVICES

class PromotionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app=Path(self.temp.name)/"nod"
        shutil.copytree(ROOT/"apps/nod",self.app)
        self.lock=json.loads((self.app/"image-lock.json").read_text())
        self.config=json.loads((self.app/"config.json").read_text())
        revision="a"*40 if self.lock["upstream_revision"]!="a"*40 else "b"*40
        commit="c"*40
        tag=f"{revision}-{commit}-123-1"
        self.kw=dict(current=self.lock["upstream_revision"],revision=revision,version="0.1.0",
                     upstream_run=99,run_id=123,attempt=1,catalog_commit=commit,
                     images={name:f"ghcr.io/progregorybrunel/nod-{name}:{tag}@sha256:{i:064x}"
                             for i,name in enumerate(SERVICES,1)})
    def test_exact_promotion(self):
        result=prepare(self.app,**self.kw)
        self.assertEqual(len(result),4)
        self.assertIn("Agent IA personnel",result[self.app/"metadata/description.md"])
        self.assertIn("agent IA personnel",json.loads(result[self.app/"config.json"])["description"])
        new=json.loads(result[self.app/"config.json"])
        self.assertEqual(new["tipi_version"],self.config["tipi_version"]+1)
        self.assertEqual(new["available"],self.config["available"])
        for k in set(self.config)-{"version","tipi_version","description","updated_at"}:
            self.assertEqual(new[k],self.config[k])
        compose=result[self.app/"docker-compose.yml"]
        reverse=compose
        for name in SERVICES:
            reverse=reverse.replace(self.kw["images"][name],self.lock["images"][name])
        reverse=reverse.replace('NOD_APP_VERSION: "'+self.kw["revision"]+'"','NOD_APP_VERSION: "'+self.kw["current"]+'"')
        self.assertEqual(reverse,(self.app/"docker-compose.yml").read_text())
        self.assertEqual(json.loads(result[self.app/"image-lock.json"])["images"],self.kw["images"])
    def test_stale(self):
        with self.assertRaises(ValueError):
            prepare(self.app,**dict(self.kw,current="d"*40))
    def test_bad_image(self):
        for bad in ("docker.io/test:latest",self.kw["images"]["server"].split("@")[0]):
            images=dict(self.kw["images"],server=bad)
            with self.assertRaises(ValueError):
                prepare(self.app,**dict(self.kw,images=images))
    def test_wrong_digest_tag(self):
        images=dict(self.kw["images"],server=self.kw["images"]["server"].replace("-123-1@","-456-1@"))
        with self.assertRaises(ValueError):
            prepare(self.app,**dict(self.kw,images=images))
    def test_topology_unchanged(self):
        p=self.app/"docker-compose.yml"
        p.write_text(p.read_text().replace(self.lock["images"]["server"],self.lock["images"]["browser"]))
        with self.assertRaises(ValueError):
            prepare(self.app,**self.kw)

if __name__=="__main__":
    unittest.main()
