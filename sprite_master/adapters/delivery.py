"""出力先別の排他と、全対象をまとめる出力専用の復旧記録。"""

from contextlib import contextmanager, ExitStack
import hashlib
import os
from pathlib import Path
import shutil
import signal
import tempfile
import threading
import uuid

from ..core.model import Problem
from .workspace import safe, checked
from .locking import lock
from .transactions import content, fingerprint, replace, _finish, _verify
from .generations import encode

JOURNALS = ".SpriteMaster/ExportTransactions"


def absolute(path):
    p = Path(path).absolute()
    if ".." in p.parts:
        raise Problem("INVALID_ARGUMENT", str(p), 2)
    if len(p.parts) > 1:
        safe(Path(p.anchor), "/".join(p.parts[1:]))
    return p.resolve()


def normalized(path):
    name = absolute(path).as_posix()
    return name.lower() if os.name == "nt" else name


def identity(path):
    return hashlib.sha256(normalized(path).encode()).hexdigest()


def manifest(root, output):
    return safe(root, ".SpriteMaster/Exports/"+identity(output)+".json")


@contextmanager
def locked(outputs):
    with ExitStack() as stack:
        for path in sorted(set(outputs), key=lambda p: normalized(p).encode()):
            folder = safe(Path(tempfile.gettempdir()).resolve(), "SpriteMasterLocks/"+identity(path))
            folder.mkdir(parents=True, exist_ok=True)
            try:
                stack.enter_context(lock(folder, editor=True))
            except Problem as exc:
                raise Problem("SESSION_LOCKED", str(path), 5) from exc
        yield


@contextmanager
def critical():
    main = threading.current_thread() is threading.main_thread()
    if main:
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        yield
    finally:
        if main:
            signal.signal(signal.SIGINT, old)


def resolve(root, output, name, images):
    if name == "@manifest" and not images:
        return manifest(root, output)
    path = safe(absolute(output), name)
    if path.is_relative_to(root/".SpriteMaster"):
        raise Problem("INVALID_OUTPUT", str(path))
    return path


def managed_files(raw, output):
    if raw is None:
        return {}
    obj = checked(raw, "ExportManifest")
    name = next((Path(f["path"]).stem for f in obj["files"]
                 if "/" not in f["path"] and Path(f["path"]).stem.lower() == output.name.lower()), "")
    required = {name+".json"}
    if obj["format"] == "Atlas":
        required.update({name+"_Atlas.json", name+"_Atlas.png"})
    files = {item["path"]: item["hash"] for item in obj["files"]}
    if (normalized(output) != obj["output"] or name.lower() != output.name.lower()
            or {p for p in files if "/" not in p} != required
            or len(set(p.lower() for p in files)) != len(obj["files"])):
        raise Problem("INVALID_MANIFEST", str(output), 4)
    return files


def rows(root, folder, record, original=None):
    seen = set()
    for group in record["outputs"]:
        out = (original or {}).get(group["outputId"], absolute(group["output"]))
        key = identity(out)
        if key != group["outputId"] or normalized(out) != group["output"]:
            raise Problem("INVALID_TRANSACTION", str(out), 4)
        images = record["type"] == "ImageTransaction"
        if not images:
            meta = next((r for r in group["files"] if r["path"] == "@manifest"), None)
            if meta:
                old_map, new_map = (managed_files(_verify(safe(folder, part+"/"+key+"/@manifest"),
                                                         meta[field]), out)
                                    for part, field in (("Original", "originalHash"), ("Modified", "modifiedHash")))
            else:
                old_map = new_map = managed_files(content(manifest(root, out)), out)
        for row in group["files"]:
            name = row["path"]
            dest = resolve(root, out, name, images)
            if not images and name != "@manifest":
                if (row["originalHash"] is not None and old_map.get(name) != row["originalHash"]
                        or new_map.get(name) != row["modifiedHash"]):
                    raise Problem("INVALID_TRANSACTION", str(dest), 4)
            if dest in seen or row["originalHash"] == row["modifiedHash"]:
                raise Problem("INVALID_TRANSACTION", str(dest), 4)
            seen.add(dest)
            old, new = (safe(folder, part+"/"+key+"/"+name) for part in ("Original", "Modified"))
            yield dest, row["originalHash"], row["modifiedHash"], old, new


def restore(root, folder, record, checkpoint):
    state = record["state"]
    items = list(rows(root, folder, record))
    for dest, before, after, old, new in items:
        _verify(old, before)
        _verify(new, after)
        _verify(dest, *{"Prepared": (before,), "Applying": (before, after), "Committed": (after,)}[state])
    if state == "Applying":
        for dest, before, after, old, new in reversed(items):
            raw = _verify(old, before)
            if _verify(dest, before, after) != raw:
                replace(dest, raw)
                _verify(dest, before)
                checkpoint("Restored")
    _finish(folder)


def recover_outputs(root, readonly, checkpoint=lambda phase: None):
    parent = safe(root, JOURNALS)
    if not parent.exists():
        return
    for entry in sorted(parent.iterdir()):
        if readonly:
            raise Problem("RECOVERY_REQUIRED", str(entry), 5)
        folder = safe(parent, entry.name)
        name = "ImageTransaction" if safe(folder, "ImageTransaction.json").exists() else "ExportTransaction"
        record = checked(safe(folder, name+".json").read_bytes(), name)
        if record["id"] != entry.name:
            raise Problem("INVALID_TRANSACTION", str(entry), 4)
        with locked([absolute(g["output"]) for g in record["outputs"]]), critical():
            restore(root, folder, record, checkpoint)


def commit(root, groups, guard, images, progress):
    """groups の値は相対パスから変更前ハッシュ・予定バイト列への対応。"""
    if not any(groups.values()):
        guard()
        return
    token = uuid.uuid4().hex
    active = safe(root, JOURNALS+"/"+token)
    active.parent.mkdir(parents=True, exist_ok=True)
    stage = safe(root, ".SpriteMaster/.export-"+token)
    stage.mkdir()
    kind = "ImageTransaction" if images else "ExportTransaction"
    record = dict(type=kind, id=token, formatVersion=1, outputs=[])

    def state(directory, phase):
        obj = dict(record, state=phase)
        raw = encode(obj)
        checked(raw, kind)
        replace(directory/(kind+".json"), raw)
        record.update(state=phase)

    try:
        for output, changes in groups.items():
            if not changes:
                continue
            key = identity(output)
            files = []
            record["outputs"].append(dict(output=normalized(output), outputId=key, files=files))
            for name, (expected, raw) in changes.items():
                progress("Backup", name)
                prior = _verify(resolve(root, output, name, images), expected)
                files.append(dict(path=name, originalHash=expected, modifiedHash=fingerprint(raw)))
                for part, data in (("Original", prior), ("Modified", raw)):
                    if data is not None:
                        path = safe(stage, part+"/"+key+"/"+name)
                        replace(path, data)
                        _verify(path, fingerprint(data))
        state(stage, "Prepared")
        stage.rename(active)
        progress("Prepared", "")
        guard()
        items = list(rows(root, active, record, {identity(p): p for p in groups}))
        items.sort(key=lambda item: item[3].name == "@manifest")
        progress("Ready", "")
        with critical():
            state(active, "Applying")
            progress("Applying", "")
            for dest, before, after, old, new in items:
                raw = _verify(new, after)
                _verify(dest, before)
                if before is None:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as temp:
                        temp.write(raw)
                        temp.flush()
                        os.fsync(temp.fileno())
                    try:
                        if os.name == "nt":
                            os.rename(temp.name, dest)
                        else:
                            os.link(temp.name, dest)
                    finally:
                        Path(temp.name).unlink(missing_ok=True)
                else:
                    replace(dest, raw)
                progress("Applied", dest.name)
            for dest, _, after, _, _ in items:
                _verify(dest, after)
            state(active, "Committed")
            progress("Committed", "")
            _finish(active)
    except BaseException:
        if active.exists():
            with critical():
                if record["state"] == "Prepared":
                    _finish(active)
                else:
                    restore(root, active, record, lambda phase: None)
        raise
    finally:
        if stage.exists():
            shutil.rmtree(stage)
