"""Local recovery evidence, including ignored files; never follow directory links."""

import base64
import hashlib
import json
import os
import stat
from pathlib import Path

from .policy import Refused
from .repository import Repository


def entries(root: Path):
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as scan:
            children = sorted(scan, key=lambda child: child.name)
        for child in children:
            path = Path(child.path)
            if os.path.normcase(child.name) == os.path.normcase(".git"):
                if directory == root:
                    continue
                raise Refused("Nested Git metadata cannot be safely inventoried; use an independent worktree")
            info = path.lstat()
            # Junctions and other reparse points must never be traversed.
            link = path.is_symlink() or path.is_junction()
            if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT and not link:
                raise Refused(f"Unsupported reparse point: {path}")
            if not link and not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise Refused(f"Unsupported filesystem object: {path}")
            yield path
            if stat.S_ISDIR(info.st_mode) and not link:
                pending.append(path)


def file_record(path: Path) -> dict:
    if path.is_symlink():
        return {"symlink": os.readlink(path)}
    if path.is_junction():
        return {"junction": os.readlink(path)}
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {"missing": True}
    mode = stat.S_IMODE(info.st_mode)
    if stat.S_ISDIR(info.st_mode):
        return {"directory": True, "mode": mode}
    if not stat.S_ISREG(info.st_mode):
        raise Refused(f"Cannot snapshot non-file {path}")
    content = path.read_bytes()
    return {"bytes": base64.b64encode(content).decode("ascii"), "mode": mode,
            "sha256": hashlib.sha256(content).hexdigest()}


def index_contents(repo: Repository) -> dict:
    records, objects = [], set()
    for row in repo.run("ls-files", "--stage", "-z").stdout.split(b"\0"):
        if not row:
            continue
        header, name = row.split(b"\t", 1)
        mode, oid, stage = header.decode("ascii").split()
        if mode not in {"100644", "100755", "120000"}:
            raise Refused("Cannot independently restore this index entry type; operation refused")
        records.append({"path": name.decode("utf-8", errors="surrogateescape"),
                        "mode": mode, "oid": oid, "stage": int(stage)})
        objects.add(oid)
    ordered = sorted(objects)
    algorithm = repo.text("rev-parse", "--show-object-format")
    if algorithm not in {"sha1", "sha256"}:
        raise Refused("Unknown Git object format")
    blobs = {}
    if ordered:
        data = repo.run("cat-file", "--batch", input_data=("\n".join(ordered) + "\n").encode("ascii")).stdout
        position = 0
        for oid in ordered:
            newline = data.find(b"\n", position)
            fields = data[position:newline].split()
            if newline < 0 or len(fields) != 3 or fields[:2] != [oid.encode("ascii"), b"blob"]:
                raise Refused("Cannot read complete staged blob for recovery")
            size = int(fields[2])
            start, end = newline + 1, newline + 1 + size
            content = data[start:end]
            if size < 0 or len(content) != size or data[end:end + 1] != b"\n":
                raise Refused("Truncated staged blob recovery data")
            digest = hashlib.new(algorithm, b"blob " + str(size).encode("ascii") + b"\0" + content).hexdigest()
            if digest != oid:
                raise Refused("Staged blob does not match its Git object ID")
            blobs[oid] = {"bytes": base64.b64encode(content).decode("ascii"),
                          "sha256": hashlib.sha256(content).hexdigest()}
            position = end + 1
        if position != len(data):
            raise Refused("Unexpected staged blob recovery output")
    shared = repo.text("rev-parse", "--shared-index-path")
    shared_record = None
    if shared:
        path = Path(shared)
        if not path.is_absolute():
            path = repo.root / path
        path = path.resolve()
        if not path.is_relative_to(repo.common) and not path.is_relative_to(repo.gitdir):
            raise Refused("Shared index escapes Git metadata directory")
        shared_record = {"name": path.name, "record": file_record(path)}
        if shared_record["record"].get("missing"):
            raise Refused("Split index dependency is missing")
    return {"object_format": algorithm, "entries": records, "blobs": blobs, "shared_index": shared_record}


def state(repo: Repository) -> dict:
    files = {p.relative_to(repo.root).as_posix(): file_record(p) for p in entries(repo.root)}
    for raw in repo.run("ls-files", "--cached", "-z").stdout.split(b"\0"):
        if raw:
            name = raw.decode("utf-8", errors="surrogateescape")
            if name not in files:
                path = repo.root / name
                if not path.parent.resolve().is_relative_to(repo.root):
                    raise Refused("Snapshot path escapes worktree")
                files[name] = file_record(path)
    logs = {}
    for label, directory in (("common", repo.common / "logs"), ("worktree", repo.path("logs"))):
        if directory.exists():
            for path in entries(directory):
                logs[label + "/" + path.relative_to(directory).as_posix()] = file_record(path)
    metadata = {}
    for name in ("ORIG_HEAD", "REBASE_HEAD", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "AUTO_MERGE",
                 "MERGE_MSG", "rebase-merge", "rebase-apply"):
        path = repo.path(name)
        metadata[name] = file_record(path)
        if path.is_dir() and not path.is_symlink() and not path.is_junction():
            for child in entries(path):
                metadata[name + "/" + child.relative_to(path).as_posix()] = file_record(child)
    return {
        "schema_version": 2,
        "scope": "all worktree entries, including ignored/empty directories; links recorded, never followed; "
                 "root .git excluded; index bytes/staged blobs/shared index, HEAD, refs, reflogs and "
                 "rebase metadata recorded separately",
        "root": str(repo.root), "files": files, "index": file_record(repo.path("index")),
        "index_contents": index_contents(repo),
        "head_file": file_record(repo.path("HEAD")), "head": repo.text("rev-parse", "HEAD"),
        "refs": repo.text("for-each-ref", "--format=%(refname) %(objectname) %(symref)"),
        "reflogs": logs, "metadata": metadata,
    }


def write_verified(path: Path, value: dict) -> None:
    payload = json.dumps(value, indent=2).encode("utf-8")
    with path.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    if path.read_bytes() != payload or json.loads(path.read_bytes()) != value:
        raise Refused("Recovery evidence readback failed; no Git mutation is permitted")


def require_no_ignored(repo: Repository) -> None:
    # Fast refusal before walking dependency/cache directories. The filesystem pass
    # also finds empty ignored directories and dangling links Git may not enumerate.
    if repo.run("ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z").stdout:
        raise Refused("Ignored files/directories present; preserve them and use a clean independent rebase worktree")
    names = []
    for path in entries(repo.root):
        if path.is_junction():
            raise Refused("Directory junction present; rebase cannot preserve external target bytes")
        name = path.relative_to(repo.root).as_posix()
        if path.is_dir() and not path.is_symlink() and not path.is_junction():
            name += "/"
        names.append(name.encode("utf-8", errors="surrogateescape"))
    if names:
        result = repo.run("check-ignore", "-z", "--stdin", input_data=b"\0".join(names) + b"\0", check=False)
        if result.returncode not in (0, 1):
            raise Refused("Cannot determine ignored filesystem objects; rebase refused")
        if result.stdout:
            raise Refused("Ignored filesystem object present; preserve it before rebase")
