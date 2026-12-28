"""移動先と管理情報の照合。外部出力先には触れない。"""

from dataclasses import replace
from pathlib import Path
import re

from . import workspace as ws
from .generations import entries, encode, own, remap
from .json_io import parse_json
from ..core.model import Problem


def metadata(root, source):
    files = {}
    settings = ws.safe(root, ".SpriteMaster/Settings.json")
    if settings.exists():
        files["@settings"] = settings.read_bytes()
    for folder, item in entries(root):
        if item["target"] == source:
            files["@generation/"+item["id"]] = (folder/"Generation.json").read_bytes()
    for path in ws.safe(root, ".SpriteMaster/Exports").glob("*.json"):
        raw = ws.safe(root, ".SpriteMaster/Exports/"+path.name).read_bytes()
        obj = ws.checked(raw, "ExportManifest")
        if obj["source"] == source:
            if not re.fullmatch("[a-f0-9]{64}", path.stem):
                raise Problem("INVALID_MANIFEST", path.name)
            files["@export/"+path.stem] = raw
    return files


def redirect(files, old, new):
    changes = {}
    for path, raw in files.items():
        if not path.startswith("@"):
            continue
        obj = parse_json(raw)
        if path == "@settings":
            if (not isinstance(obj, dict) or not isinstance(obj.get("lastExports", {}), dict)
                    or not isinstance(obj.get("views", {}), dict) or not isinstance(obj.get("recent", []), list)):
                raise Problem("INVALID_SETTINGS", path, 4)
            exports = obj.get("lastExports", {})
            if old in exports:
                if new in exports:
                    raise Problem("ALREADY_EXISTS", new)
                exports[new] = exports.pop(old)
            views = obj.get("views", {})
            if old in views:
                views[new] = views.pop(old)
            if "recent" in obj:
                obj["recent"] = [new if p == old else p for p in obj["recent"]]
            if isinstance(obj.get("openTabs"), list):
                obj["openTabs"] = [new if p == old else p for p in obj["openTabs"]]
            if obj.get("activeTab") == old:
                obj["activeTab"] = new
            if obj == parse_json(raw):
                continue
        elif path.startswith("@export/"):
            obj["source"] = new
        else:
            obj["target"] = new
        changes[path] = encode(obj)
    return changes


def destination(root, target):
    path = ws.safe(root, target)
    if (target.split("/")[0].lower() in ("palettes", ".spritemaster") or
            not re.fullmatch("[A-Za-z0-9_-]+", path.name) or path.name.lower() in ws.RESERVED or
            any(part.startswith(".") for part in target.split("/"))):
        raise Problem("INVALID_NAME", target)
    if path.exists() or any((p/(p.name+".json")).exists() for p in path.parents
                            if p != root and p.is_relative_to(root)):
        raise Problem("ALREADY_EXISTS", target)


def reserve(batch, dest):
    try:
        destination(batch.root, dest)
    except Problem as exc:
        if batch.expected and exc.code == "ALREADY_EXISTS":
            raise Problem("EXTERNAL_MODIFICATION", dest, 6) from exc
        raise
    for item in list(batch.copies) + ([batch.move[1]] if batch.move else []):
        a, b = item.casefold()+"/", dest.casefold()+"/"
        if a.startswith(b) or b.startswith(a):
            raise Problem("ALREADY_EXISTS", dest)


def relocate(batch, doc, op):
    if batch.target == ".":
        raise Problem("INVALID_ARGUMENT", batch.target, 2)
    if op["type"] == "DuplicateSprite":
        dest = op["destination"]
        reserve(batch, dest)
        batch.copies[dest] = doc
        return doc
    # 管理対象外のファイルがあれば、取り残したまま移動しない。
    folder = ws.folder(batch.root, batch.target)
    for entry in folder.iterdir():
        if entry.name in ("Elements", "Animations"):
            if any(p.relative_to(batch.root).as_posix() not in batch.files for p in entry.iterdir()):
                raise Problem("UNMANAGED_FILE", entry.name, 5)
        elif entry.relative_to(batch.root).as_posix() not in batch.files:
            raise Problem("UNMANAGED_FILE", entry.name, 5)
    parent = op.get("parentFolder", Path(doc.target).parent.as_posix())
    name = op.get("newName", Path(doc.target).name)
    dest = name if parent == "." else parent+"/"+name
    reserve(batch, dest)
    batch.move = batch.target, dest
    return replace(doc, target=dest)


def plan(batch, session, changes):
    src = batch.target
    for dest, doc in batch.copies.items():
        clone = type(session)(batch.base)
        clone.doc = doc
        files = batch.files | batch.storage.plan(clone)[0]
        changes.update(remap({k: v for k, v in own(files, src).items() if v is not None}, src, dest))
    if batch.move:
        dest = batch.move[1]
        snapshot = own(batch.files | changes, src)
        for path in snapshot:
            key = src+"/"+path
            if key in batch.files:
                changes[key] = None
            else:
                changes.pop(key, None)
        changes.update(remap({p: v for p, v in snapshot.items() if v is not None}, src, dest))
        changes.update(redirect(batch.files, src, dest))


def clean(root, target):
    folder = ws.safe(root, target)
    for directory in (ws.safe(folder, "Animations"), ws.safe(folder, "Elements"), folder):
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()
