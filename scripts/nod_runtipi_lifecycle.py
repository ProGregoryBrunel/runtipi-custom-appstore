"""Review-only Nod lifecycle orchestration; no production CLI entry point.

Requires a trusted root-owned deployment, all administration serialized by the
operator, and the native Runtipi CLI. Never call while UI/cron/other Docker
operations can race. The lock only serializes cooperating callers.
"""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tarfile
import tempfile
import time

from nod_backup_metadata import capture, restore, serialize

APP = "nod:pro-runtipi"
PROJECT = "nod_pro-runtipi"
SERVICES = {"server", "postgres", "runtime", "browser", "workspace", "workspace-network"}
DATASETS = {"server-data", "postgres-data", "browser-data", "workspace-data", "workspace-tools"}
ARCHIVE = re.compile(r"nod-pro-runtipi-[0-9]+\.tar\.gz")
MAX_MANIFEST = 64 * 1024 * 1024

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def private_directory(path):
    path = Path(path)
    s = path.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid == 0 and s.st_gid == 0
            and stat.S_IMODE(s.st_mode) == 0o700 and path.resolve() == path,
            "Expected private root-owned directory")

def secure_file(path, mode=0o600):
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1, "Unsafe file type")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        current = os.fstat(fd)
        require((s.st_dev, s.st_ino) == (current.st_dev, current.st_ino), "File changed")
        os.fchown(fd, 0, 0)
        os.fchmod(fd, mode)
    finally:
        os.close(fd)

def atomic_write(path, data):
    private_directory(path.parent)
    fd, name = tempfile.mkstemp(prefix=".nod-tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        dfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def read_private(path, limit=MAX_MANIFEST):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        s = os.fstat(stream.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_uid == 0 and s.st_gid == 0
                and s.st_nlink == 1 and stat.S_IMODE(s.st_mode) == 0o600,
                "Untrusted metadata or receipt")
        require(s.st_size <= limit, "Metadata exceeds size limit")
        content = stream.read(limit+1)
        require(len(content) <= limit, "Metadata exceeds size limit")
        return content

def sha256(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        s = os.fstat(stream.fileno())
        require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid == 0
                and s.st_gid == 0 and stat.S_IMODE(s.st_mode) == 0o600,
                "Unsafe archive")
        h = hashlib.sha256()
        for block in iter(lambda: stream.read(1024*1024), b""):
            h.update(block)
        return h.hexdigest()

def archive_manifest(path):
    # Read a single regular manifest. Never extract here.
    with tarfile.open(path, "r:gz") as archive:
        found = [m for m in archive if m.name.removeprefix("./") == "user-config/metadata.json"]
        require(len(found) == 1 and found[0].isreg() and found[0].size <= MAX_MANIFEST,
                "Missing, duplicate or invalid archive manifest")
        with archive.extractfile(found[0]) as stream:
            data = stream.read(MAX_MANIFEST+1)
        require(len(data) <= MAX_MANIFEST, "Archive manifest too large")
        return data

def archive_names(directory):
    private_directory(directory)
    return {p.name for p in directory.iterdir() if ARCHIVE.fullmatch(p.name)}

class NativeAdapter:
    """Concrete CLI adapter for review. Not exposed as a runnable program."""
    def __init__(self):
        self.base = Path("/opt/runtipi")
        self.cli = self.base / "runtipi-cli"

    def _run(self, *args, timeout=3600):
        result = subprocess.run(args, cwd=self.base, capture_output=True, text=True,
                                timeout=timeout, check=False)
        # Native logs may contain sensitive environment details. Do not print.
        require(result.returncode == 0, "Native command failed; inspect private Runtipi job log")
        return result.stdout

    def version(self):
        return self._run(str(self.cli), "version", timeout=30)

    def state(self):
        ids = set()
        for label in ("runtipi.appurn="+APP, "com.docker.compose.project="+PROJECT):
            ids.update(self._run("docker","ps","-aq","--filter","label="+label,timeout=30).split())
        if not ids:
            return {}
        objects = json.loads(self._run("docker","inspect",*sorted(ids),timeout=30))
        result = {}
        for obj in objects:
            labels = obj["Config"]["Labels"]
            require(labels.get("runtipi.appurn") == APP and
                    labels.get("com.docker.compose.project") == PROJECT,
                    "Unexpected Nod container labels")
            service = labels.get("com.docker.compose.service")
            require(service in SERVICES and service not in result, "Unexpected or duplicate service")
            s = obj["State"]
            health = (s.get("Health") or {}).get("Status")
            result[service] = (s["Status"], health)
        return result

    def command(self, operation, *args):
        require(operation in {"start", "stop", "backup", "restore"}, "Operation not permitted")
        require((operation == "restore" and len(args)==1 and ARCHIVE.fullmatch(args[0]))
                or (operation != "restore" and not args), "Invalid command arguments")
        self._run(str(self.cli),"app",operation,APP,*args)

    def wait_healthy(self):
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            state = self.state()
            if set(state)==SERVICES and all(s=="running" and h in (None,"healthy")
                                             for s,h in state.values()):
                return
            time.sleep(3)
        raise RuntimeError("Nod did not reach healthy state")

class Lifecycle:
    def __init__(self, base, native):
        self.base = Path(base)
        self.native = native
        self.private = self.base/"user-config/pro-runtipi/nod"
        self.data = self.private/"runtime-data"
        self.app_data = self.base/"app-data/pro-runtipi/nod"
        self.backups = self.base/"backups/pro-runtipi/nod"
        # Outside the directories replaced by native restore, not in the archive.
        self.state = self.backups/".nod-managed"
        self.manifest = self.private/"metadata.json"
        self.installed = self.base/"apps/pro-runtipi/nod"

    def _preflight(self):
        require(os.geteuid()==0, "Root required")
        require(self.native.version().splitlines()[0].strip()=="Version: v4.12.0",
                "Unreviewed Runtipi version")
        for path in (self.private.parent, self.app_data.parent, self.private,
                     self.app_data, self.backups, self.state):
            private_directory(path)
        require(self.data.resolve()==self.data and self.data.is_dir(), "Unsafe runtime-data")
        require(set(p.name for p in self.data.iterdir())==DATASETS, "Unexpected dataset layout")
        for name in DATASETS:
            p=self.data/name
            require(p.is_dir() and p.resolve()==p, "Unsafe dataset")
        require(self.installed.is_dir() and self.installed.resolve()==self.installed,
                "Nod is not installed")
        for path in (self.private/"app.env", self.private/"docker-compose.yml"):
            read_private(path)
        require((self.private/"app.env").read_text().strip()==
                "NOD_PRIVATE_DATA_DIR="+str(self.data), "Unexpected private data path")
        secure_file(self.app_data/"app.env")

    @contextlib.contextmanager
    def _lock(self):
        private_directory(self.state)
        fd = os.open(self.state/"lock", os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK, 0o600)
        try:
            s = os.fstat(fd)
            require(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1
                    and stat.S_IMODE(s.st_mode)==0o600, "Unsafe lock")
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self._preflight()
            yield
        finally:
            os.close(fd)

    def _stopped(self):
        state = self.native.state()
        require(all(s in ("exited","created") for s,_ in state.values()),
                "Nod writers are not stopped")

    def _stop(self):
        state = self.native.state()
        if any(s=="running" for s,_ in state.values()):
            require(set(state)==SERVICES and all(s=="running" for s,_ in state.values()),
                    "Partially running stack; manual inspection required")
            self.native.command("stop")
            self._stopped()
            return True
        self._stopped()
        # Explicit native stop also synchronizes Runtipi's database status.
        self.native.command("stop")
        self._stopped()
        return False

    def _start(self):
        self._stopped()
        try:
            self.native.command("start")
            self.native.wait_healthy()
            # Runtipi can widen app-data; keep its private store parent protected.
            os.chmod(self.app_data,0o700)
            secure_file(self.app_data/"app.env")
        except Exception:
            # Do not let a failed start be treated as a successful recovery.
            self.native.command("stop")
            self._stopped()
            raise

    def _receipt(self,name):
        require(bool(ARCHIVE.fullmatch(name)), "Invalid backup filename")
        return self.state/(name+".json")

    def _backup_stopped(self):
        self._stopped()
        manifest=serialize(capture(self.data)).encode()
        require(len(manifest)<=MAX_MANIFEST, "Manifest exceeds limit")
        atomic_write(self.manifest,manifest)
        before=archive_names(self.backups)
        self.native.command("backup")
        self._stopped()
        new=archive_names(self.backups)-before
        require(len(new)==1, "Expected exactly one new native archive")
        name=new.pop()
        archive=self.backups/name
        secure_file(archive)
        require(archive_manifest(archive)==manifest, "Archive does not contain fresh manifest")
        require(capture(self.data)==json.loads(manifest), "Data metadata changed during backup")
        receipt={"schema":1,"archive":name,"sha256":sha256(archive),
                 "manifest_sha256":hashlib.sha256(manifest).hexdigest()}
        atomic_write(self._receipt(name),json.dumps(receipt,sort_keys=True).encode()+b"\n")
        return name

    def backup(self):
        with self._lock():
            was_running=self._stop()
            name=self._backup_stopped()
            if was_running:
                self._start()
            return name

    def _verified_archive(self,name):
        receipt=json.loads(read_private(self._receipt(name),16384))
        require(receipt.get("schema")==1 and receipt.get("archive")==name, "Invalid receipt")
        archive=self.backups/name
        require(sha256(archive)==receipt.get("sha256"), "Archive digest mismatch")
        manifest=archive_manifest(archive)
        require(hashlib.sha256(manifest).hexdigest()==receipt.get("manifest_sha256"),
                "Manifest digest mismatch")
        return manifest

    def restore_backup(self,name,*,confirmed=False):
        require(confirmed is True, "Explicit restore confirmation required")
        with self._lock():
            expected=self._verified_archive(name)
            # Cross-version and cross-secret restores require a separate recipe.
            # Compare the exact reviewed override/configuration and stored app
            # credentials BEFORE changing any data. Never print their contents.
            with tarfile.open(self.backups/name,"r:gz") as archive:
                members=archive.getmembers()
                for member,local in (("app/config.json",self.installed/"config.json"),
                                    ("app/docker-compose.yml",self.installed/"docker-compose.yml"),
                                    ("app-data/app.env",self.app_data/"app.env"),
                                    ("user-config/app.env",self.private/"app.env"),
                                    ("user-config/docker-compose.yml",self.private/"docker-compose.yml")):
                    matches=[m for m in members if m.name.removeprefix("./")==member]
                    require(len(matches)==1 and matches[0].isreg() and matches[0].size<=1024*1024,
                            "Missing reviewed archive configuration")
                    require(archive.extractfile(matches[0]).read()==local.read_bytes(),
                            "Archive configuration differs; manual recovery required")
            self._stop()
            recovery=self._backup_stopped()
            require(recovery!=name, "Recovery archive collision")
            # Retention may have deleted the requested old archive; never restore
            # if it disappeared or changed during the safety backup.
            require(self._verified_archive(name)==expected, "Target archive changed")
            self.native.command("restore",name)
            self._stopped()
            # Native restore recreates these directories as 0755 root. Parent
            # store directories remain 0700 and are not part of this restore.
            for path in (self.private,self.app_data):
                require(path.is_dir() and path.resolve()==path, "Unsafe restored directory")
                os.chown(path,0,0)
                os.chmod(path,0o700)
            for path in (self.manifest,self.private/"app.env",self.private/"docker-compose.yml",
                         self.app_data/"app.env"):
                secure_file(path)
            require(read_private(self.manifest)==expected,"Restored manifest differs")
            restore(self.data,json.loads(expected))
            require(capture(self.data)==json.loads(expected),"Metadata repair failed")
            # Intentionally leave stopped, even if it was previously running.
            # Operator verifies effective credentials, config and health plan
            # before using native start. Native UI must not auto-start this job.
            return recovery
