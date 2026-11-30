"""Experimental Linux metadata round-trip helper for Nod.

No production entry point. Call only with all Nod writers stopped and a trusted
backup, under a private root-owned parent. The manifest is outside the data tree.
Does not read file contents or follow symlinks. No data deletion.
"""
import json
import os
import stat

FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
SCHEMA = 1

def _entry(st, target=None):
    if stat.S_ISDIR(st.st_mode):
        kind = "directory"
    elif stat.S_ISREG(st.st_mode):
        if st.st_nlink != 1 or st.st_mode & (stat.S_ISUID | stat.S_ISGID):
            raise ValueError("Hardlinked or set-ID regular file is unsupported")
        kind = "file"
    elif stat.S_ISLNK(st.st_mode):
        if st.st_nlink != 1:
            raise ValueError("Hardlinked symlink is unsupported")
        kind = "symlink"
    else:
        raise ValueError("Unsupported special file (socket, FIFO or device)")
    mode = stat.S_IMODE(st.st_mode)
    if kind == "directory" and mode & stat.S_ISUID:
        raise ValueError("Set-UID directory is unsupported")
    result = {"kind": kind, "uid": st.st_uid, "gid": st.st_gid, "mode": mode}
    if kind == "symlink":
        result["target"] = target
    return result

def _inventory(fd):
    root = os.fstat(fd)
    entries = {".": _entry(root)}
    def walk(directory, prefix):
        for name in sorted(os.listdir(directory)):
            relative = prefix + name
            s = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if s.st_dev != root.st_dev:
                raise ValueError("Unexpected filesystem boundary")
            target = os.readlink(name, dir_fd=directory) if stat.S_ISLNK(s.st_mode) else None
            entries[relative] = _entry(s, target)
            if stat.S_ISDIR(s.st_mode):
                child = os.open(name, FLAGS, dir_fd=directory)
                try:
                    current = os.fstat(child)
                    if (current.st_dev, current.st_ino) != (s.st_dev, s.st_ino):
                        raise ValueError("Directory changed while scanning")
                    walk(child, relative + "/")
                finally:
                    os.close(child)
    walk(fd, "")
    return entries

def capture(root):
    fd = os.open(root, FLAGS)
    try:
        return {"schema": SCHEMA, "entries": _inventory(fd)}
    finally:
        os.close(fd)

def _validate(manifest):
    if type(manifest) is not dict or set(manifest) != {"schema", "entries"} or manifest["schema"] != SCHEMA:
        raise ValueError("Invalid metadata manifest")
    entries = manifest["entries"]
    if type(entries) is not dict or "." not in entries:
        raise ValueError("Missing root metadata")
    for path, e in entries.items():
        if type(path) is not str or (path != "." and any(p in ("", ".", "..") or "\x00" in p for p in path.split("/"))):
            raise ValueError("Unsafe metadata path")
        if type(e) is not dict or e.get("kind") not in ("directory", "file", "symlink"):
            raise ValueError("Invalid entry type")
        expected = {"kind", "uid", "gid", "mode"}
        if e["kind"] == "symlink":
            expected.add("target")
            if type(e.get("target")) is not str or "\x00" in e["target"]:
                raise ValueError("Invalid symlink target")
        if set(e) != expected:
            raise ValueError("Unexpected entry metadata")
        for key in ("uid", "gid"):
            if type(e[key]) is not int or not 0 <= e[key] < 2**32-1:
                raise ValueError("Invalid numeric owner")
        max_mode = 0o3777 if e["kind"] == "directory" else 0o777
        if type(e["mode"]) is not int or not 0 <= e["mode"] <= max_mode:
            raise ValueError("Unsupported mode")
        if path == "." and e["kind"] != "directory":
            raise ValueError("Root must be a directory")
    return entries

def _parent(root_fd, relative):
    parts = relative.split("/")
    fd = os.dup(root_fd)
    try:
        for component in parts[:-1]:
            child = os.open(component, FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd, parts[-1]
    except BaseException:
        os.close(fd)
        raise

def restore(root, manifest):
    """Apply numeric UID/GID and mode after a complete preflight.

    Caller must ensure a stopped, isolated tree, trusted manifest, no mount
    changes, no concurrent writers and sufficient privileges. Not transactional:
    on failure keep the app stopped. Never apply to untrusted downloaded backups.
    """
    expected = _validate(manifest)
    root_fd = os.open(root, FLAGS)
    try:
        actual = _inventory(root_fd)
        if set(expected) != set(actual):
            raise ValueError("Restored tree inventory differs from manifest")
        for name, e in expected.items():
            a = actual[name]
            if e["kind"] != a["kind"] or e.get("target") != a.get("target"):
                raise ValueError("Restored entry type or symlink target differs")
        # Children before parents; root is applied last.
        paths = sorted((p for p in expected if p != "."), key=lambda p:(-p.count("/"), p))
        for relative in paths:
            e = expected[relative]
            parent_fd, name = _parent(root_fd, relative)
            try:
                if e["kind"] == "symlink":
                    if os.readlink(name, dir_fd=parent_fd) != e["target"]:
                        raise ValueError("Symlink changed")
                    os.chown(name, e["uid"], e["gid"], dir_fd=parent_fd, follow_symlinks=False)
                else:
                    flags = FLAGS if e["kind"] == "directory" else os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                    fd = os.open(name, flags, dir_fd=parent_fd)
                    try:
                        s = os.fstat(fd)
                        if _entry(s)["kind"] != e["kind"] or s.st_dev != os.fstat(root_fd).st_dev:
                            raise ValueError("Entry changed")
                        os.fchown(fd, e["uid"], e["gid"])
                        os.fchmod(fd, e["mode"])
                    finally:
                        os.close(fd)
            finally:
                os.close(parent_fd)
        e = expected["."]
        os.fchown(root_fd, e["uid"], e["gid"])
        os.fchmod(root_fd, e["mode"])
        if _inventory(root_fd) != expected:
            raise ValueError("Metadata verification failed")
    finally:
        os.close(root_fd)

def serialize(manifest):
    _validate(manifest)
    return json.dumps(manifest, ensure_ascii=True, sort_keys=True, indent=2) + "\n"
