"""Disposable root-only test, using synthetic data, not the live VPS."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from nod_backup_metadata import capture, restore, serialize

NODE_COPY = r"""
const fs = require('node:fs/promises');
const path = require('node:path');
const [src,dst] = process.argv.slice(1);
async function copy(src,dst) {
  const st = await fs.lstat(src);
  if(st.isSymbolicLink()) { await fs.symlink(await fs.readlink(src),dst); return; }
  const h = await fs.open(src,'r');
  try {
    const s = await h.stat();
    const fd = '/proc/self/fd/'+h.fd;
    if(s.isDirectory()) {
      await fs.mkdir(dst,{recursive:true});
      for(const name of await fs.readdir(fd)) await copy(path.join(fd,name),path.join(dst,name));
    } else if(s.isFile()) await fs.copyFile(fd,dst);
    else throw Error('unsupported');
  } finally { await h.close(); }
}
copy(src,dst).catch(e=>{console.error(e);process.exitCode=1;});
"""

class RoundTrip(unittest.TestCase):
    def setUp(self):
        self.assertEqual(os.geteuid(),0,"Run only on disposable CI runner as root")
        self.temp=tempfile.TemporaryDirectory(prefix="nod-metadata-")
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.source=self.base/"runtime-data"
        self.source.mkdir(mode=0o700)
        for name,uid,gid,mode in [
            ("server-data",1000,1000,0o700),
            ("workspace-data",1000,1000,0o755),
            ("workspace-data/connected",20001,1002,0o700),
            ("postgres-data",70,70,0o700),
            ("browser-data",1000,1000,0o700),
            ("workspace-tools",1000,1000,0o2750),
        ]:
            d=self.source/name
            d.mkdir()
            os.chown(d,uid,gid)
            os.chmod(d,mode)
            f=d/"probe"
            f.write_bytes(b"synthetic data")
            os.chown(f,uid,gid)
            os.chmod(f,0o600)
        executable=self.source/"workspace-tools"/"tool"
        executable.write_text("#!/bin/sh\n")
        os.chown(executable,1000,1000)
        os.chmod(executable,0o750)
        self.outside=self.base/"outside"
        self.outside.write_text("unchanged")
        self.outside.chmod(0o640)
        link=self.source/"workspace-data"/"link"
        link.symlink_to(self.outside)
        os.chown(link,20001,1002,follow_symlinks=False)

    def simulate(self):
        stage=self.base/"quarantine"
        subprocess.run(["node","-e",NODE_COPY,str(self.source),str(stage)],check=True)
        copied=self.base/"stage"
        extracted=self.base/"extracted"
        final=self.base/"restored"
        opts="{recursive:true,dereference:false,verbatimSymlinks:true}"
        def cp(src,dst):
            subprocess.run(["node","-e",
              "require('node:fs/promises').cp(process.argv[1],process.argv[2],"+opts+").catch(e=>{console.error(e);process.exitCode=1})",
              str(src),str(dst)],check=True)
        cp(stage,copied)
        archive=self.base/"backup.tar.gz"
        subprocess.run(["tar","-zcpf",str(archive),"-C",str(copied),"."],check=True)
        extracted.mkdir()
        subprocess.run(["tar","-xzpf",str(archive),"-C",str(extracted)],check=True)
        cp(extracted,final)
        return final

    def test_roundtrip(self):
        manifest=json.loads(serialize(capture(self.source)))
        target=self.simulate()
        before=capture(target)
        self.assertNotEqual(before,manifest)
        self.assertEqual(before["entries"]["postgres-data"]["uid"],0)
        # Also model potentially lost regular-file metadata; never assume cp
        # preserves ownership on every filesystem or Node release.
        os.chown(target/"workspace-data"/"connected"/"probe",0,0)
        os.chmod(target/"workspace-data"/"connected"/"probe",0o777)
        restore(target,manifest)
        self.assertEqual(capture(target),manifest)
        self.assertEqual((target/"workspace-data"/"connected"/"probe").read_bytes(),b"synthetic data")
        self.assertEqual(self.outside.read_text(),"unchanged")
        self.assertEqual(self.outside.stat().st_mode & 0o777,0o640)
        restore(target,manifest)
        self.assertEqual(capture(target),manifest)

    def test_mismatch_and_traversal(self):
        manifest=capture(self.source)
        target=self.simulate()
        before=capture(target)
        for invalid in ("../outside","/etc/passwd"):
            bad=copy.deepcopy(manifest)
            bad["entries"][invalid]=bad["entries"]["postgres-data"]
            with self.assertRaises(ValueError):
                restore(target,bad)
            self.assertEqual(capture(target),before)
        bad=copy.deepcopy(manifest)
        bad["entries"]["workspace-data/link"]["target"]="/etc/passwd"
        with self.assertRaises(ValueError):
            restore(target,bad)
        self.assertEqual(capture(target),before)
        (target/"extra").touch()
        with self.assertRaises(ValueError):
            restore(target,manifest)

    def test_unsupported(self):
        f=self.source/"workspace-data"/"probe"
        link=f.with_name("hardlink")
        os.link(f,link)
        with self.assertRaises(ValueError):
            capture(self.source)
        link.unlink()
        fifo=f.with_name("fifo")
        os.mkfifo(fifo)
        with self.assertRaises(ValueError):
            capture(self.source)
        fifo.unlink()
        f.chmod(0o4755)
        with self.assertRaises(ValueError):
            capture(self.source)

if __name__=="__main__":
    unittest.main()
