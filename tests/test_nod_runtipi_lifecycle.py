"""Orchestration unit tests. Fake native CLI, real filesystem/tar, no Docker."""
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from nod_runtipi_lifecycle import Lifecycle, SERVICES, DATASETS, read_private
from nod_backup_metadata import capture

class FakeNative:
    def __init__(self,base):
        self.base=base
        self.running=True
        self.calls=[]
        self.number=0
        self.bad_manifest=False
        self.fail_restore=False
        self.version_value="Version: v4.12.0"

    def version(self):
        return self.version_value

    def state(self):
        return {s:("running" if self.running else "exited",None) for s in SERVICES}

    def wait_healthy(self):
        self.calls.append("healthy")

    def command(self,op,*args):
        self.calls.append(op)
        if op=="stop":
            self.running=False
        elif op=="start":
            self.running=True
        elif op=="backup":
            assert not self.running
            self.number+=1
            path=self.base/"backups/pro-runtipi/nod"/f"nod-pro-runtipi-{self.number}.tar.gz"
            with tarfile.open(path,"w:gz") as archive:
                for source,name in (("app-data","app-data"),("apps","app"),("user-config","user-config")):
                    archive.add(self.base/source/"pro-runtipi/nod",arcname=name,
                                filter=lambda t: None if self.bad_manifest and t.name.endswith("/metadata.json") else t)
            path.chmod(0o600)
        elif op=="restore":
            assert not self.running
            if self.fail_restore:
                raise RuntimeError("synthetic native restore failure")
            # Test-owned archive only. Simulate directory metadata loss,
            # without extracting a caller-provided archive.
            path=self.base/"backups/pro-runtipi/nod"/args[0]
            with tarfile.open(path,"r:gz") as archive:
                for name,target in (("user-config","user-config"),("app-data","app-data"),("app","apps")):
                    root=self.base/target/"pro-runtipi/nod"
                    shutil.rmtree(root)
                    root.mkdir()
                    for m in archive.getmembers():
                        if m.name==name or not m.name.startswith(name+"/"):
                            continue
                        rel=m.name[len(name)+1:]
                        dest=root/rel
                        if m.isdir():
                            dest.mkdir(parents=True,exist_ok=True)
                            os.chown(dest,0,0)
                            dest.chmod(0o755)
                        elif m.isreg():
                            dest.parent.mkdir(parents=True,exist_ok=True)
                            dest.write_bytes(archive.extractfile(m).read())
                            dest.chmod(m.mode)
                        else:
                            raise RuntimeError("Unexpected synthetic file")

class TestLifecycle(unittest.TestCase):
    def setUp(self):
        self.assertEqual(os.geteuid(),0)
        self.temp=tempfile.TemporaryDirectory(prefix="nod-lifecycle-")
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.native=FakeNative(self.base)
        self.life=Lifecycle(self.base,self.native)
        for d in (self.life.private,self.life.app_data,self.life.installed,
                  self.life.backups,self.life.state,self.life.data):
            d.mkdir(parents=True,exist_ok=True)
            d.chmod(0o700)
        for d in (self.life.private.parent,self.life.app_data.parent):
            d.chmod(0o700)
        for dataset in DATASETS:
            d=self.life.data/dataset
            d.mkdir(mode=0o700)
            os.chown(d,70 if dataset=="postgres-data" else 1000,70 if dataset=="postgres-data" else 1000)
            (d/"file").write_text("original")
            os.chown(d/"file",1000,1000)
            (d/"file").chmod(0o600)
        for path,content in ((self.life.private/"app.env","NOD_PRIVATE_DATA_DIR="+str(self.life.data)+"\n"),
                             (self.life.private/"docker-compose.yml","services: {}\n"),
                             (self.life.app_data/"app.env","NOD_AUTH_TOKEN=synthetic\n"),
                             (self.life.installed/"config.json","{}\n"),
                             (self.life.installed/"docker-compose.yml","services: {}\n")):
            path.write_text(content)
            path.chmod(0o600)

    def test_backup_restore(self):
        metadata=capture(self.life.data)
        name=self.life.backup()
        self.assertEqual(self.native.calls,["stop","backup","start","healthy"])
        self.assertTrue(self.native.running)
        self.assertTrue(self.life._receipt(name).is_file())
        (self.life.data/"server-data/file").write_text("modified")
        self.native.calls.clear()
        recovery=self.life.restore_backup(name,confirmed=True)
        self.assertNotEqual(name,recovery)
        self.assertEqual(self.native.calls,["stop","backup","restore"])
        self.assertFalse(self.native.running)
        self.assertEqual(capture(self.life.data),metadata)
        self.assertEqual((self.life.data/"server-data/file").read_text(),"original")
        self.assertTrue(self.life._receipt(recovery).is_file())

    def test_bad_manifest_no_restart(self):
        self.native.bad_manifest=True
        with self.assertRaises(RuntimeError):
            self.life.backup()
        self.assertEqual(self.native.calls,["stop","backup"])
        self.assertFalse(self.native.running)

    def test_tampered_archive_no_stop(self):
        name=self.life.backup()
        self.native.calls.clear()
        with (self.life.backups/name).open("ab") as out:
            out.write(b"tamper")
        with self.assertRaises(RuntimeError):
            self.life.restore_backup(name,confirmed=True)
        self.assertEqual(self.native.calls,[])
        self.assertTrue(self.native.running)

    def test_config_mismatch_no_restore(self):
        name=self.life.backup()
        self.native.calls.clear()
        (self.life.app_data/"app.env").write_text("NOD_AUTH_TOKEN=changed\n")
        with self.assertRaises(RuntimeError):
            self.life.restore_backup(name,confirmed=True)
        self.assertEqual(self.native.calls,[])

    def test_native_failure_no_restart(self):
        name=self.life.backup()
        self.native.calls.clear()
        self.native.fail_restore=True
        with self.assertRaises(RuntimeError):
            self.life.restore_backup(name,confirmed=True)
        self.assertEqual(self.native.calls,["stop","backup","restore"])
        self.assertFalse(self.native.running)

    def test_refuse_unreviewed_version(self):
        self.native.version_value="Version: v4.13.0"
        with self.assertRaises(RuntimeError):
            self.life.backup()
        self.assertEqual(self.native.calls,[])

if __name__=="__main__":
    unittest.main()
