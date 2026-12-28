"""対象単位の完全な世代を検証後に公開する。"""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import uuid

from . import workspace as ws
from .transactions import fingerprint, replace, save_files
from ..core.model import Problem

BASE = ".SpriteMaster/Generations/"


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, indent="\t")+"\n").encode()


def entries(root):
    parent = ws.safe(root, BASE[:-1])
    if parent.exists():
        for path in parent.iterdir():
            if not re.fullmatch("[a-f0-9]{32}", path.name):
                continue
            folder = ws.safe(parent, path.name)
            raw = ws.safe(folder, "Generation.json").read_bytes()
            item = ws.checked(raw, "Generation")
            if item["id"] != path.name:
                raise Problem("INVALID_GENERATION", path.name, 4)
            yield folder, item


def listing(root, target):
    items = [{k: obj[k] for k in ("id", "kind", "createdAt")}
             for _, obj in entries(root) if obj["target"] == target]
    return sorted(items, key=lambda x: x["createdAt"], reverse=True)


def own(files, target):
    return {p[len(target)+1:]: v for p, v in files.items() if p.startswith(target+"/")}


def remap(files, source, dest):
    old = Path(source).name+".json"
    if old not in files:
        raise Problem("INVALID_GENERATION", source, 4)
    return {dest+"/"+(Path(dest).name+".json" if p == old else p): data for p, data in files.items()}


def read(root, target, token, kind):
    if not re.fullmatch("[0-9a-f]{32}", token):
        raise Problem("INVALID_GENERATION", token)
    folder = ws.safe(root, BASE+token)
    obj = ws.checked(ws.safe(folder, "Generation.json").read_bytes(), "Generation")
    if (obj["id"], obj["target"], obj["kind"]) != (token, target, kind):
        raise Problem("INVALID_GENERATION", token)
    src = obj["originalTarget"]
    files = {}
    for key, digest in obj["files"].items():
        if (key not in (Path(src).name+".json", "Editor.json", ws.STATES) and
                not re.fullmatch(r"(Elements/[\w-]+\.png|Animations/[\w-]+\.json)", key)):
            raise Problem("INVALID_GENERATION", key)
        raw = ws.safe(folder, "Data/"+key).read_bytes()
        if fingerprint(raw) != digest:
            raise Problem("INVALID_GENERATION", key, 4)
        files[key] = raw
    return remap(files, src, target)


def capture(root, target, files=None, auto=False):
    if files is None:
        files = ws.inventory(root, target)
    data = own(files, target)
    token = uuid.uuid4().hex
    obj = dict(type="Generation", formatVersion=1, id=token, target=target, originalTarget=target,
               createdAt=datetime.now(timezone.utc).isoformat(), kind="AutoSave" if auto else "Backup",
               files={k: fingerprint(v) for k, v in data.items()},
               dependencies={k: fingerprint(v) for k, v in files.items() if not k.startswith(target+"/")})
    record = encode(obj)
    ws.checked(record, "Generation")
    dest = ws.safe(root, BASE+token)
    stage = ws.safe(root, BASE+".tmp-"+token)
    stage.mkdir(parents=True)
    try:
        for name, raw in data.items():
            path = ws.safe(stage, "Data/"+name)
            replace(path, raw)
            if path.read_bytes() != raw:
                raise Problem("WRITE_FAILED", name, 4)
        replace(stage/"Generation.json", record)
        stage.rename(dest)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    if auto:
        for old in [i for i in listing(root, target) if i["kind"] == "AutoSave"][3:]:
            retire(root, old["id"])
    return token


def autosave(store, session):
    if not session.dirty:
        return
    with store.access(write=True, owned=True):
        target = session.base.target
        files = ws.inventory(store.root, target)
        if ws.revision(files) != session.base.revision:
            raise Problem("EXTERNAL_MODIFICATION", target, 6)
        files.update(store.plan(session)[0])
        return capture(store.root, target, {k: v for k, v in files.items() if v is not None}, True)


def newer(store):
    """最後に保存した後の自動保存。{対象: (自動保存の日時, 最後に保存した日時, ID)}。"""
    found = {}
    for _, item in entries(store.root):
        if item["kind"] == "AutoSave" and item["createdAt"] > found.get(item["target"], ("",))[0]:
            found[item["target"]] = item["createdAt"], item["id"]
    result = {}
    for target, (created, token) in found.items():
        try:
            files = own_paths(store.root, target)
        except (OSError, Problem):
            continue                # 移動や削除で、対象がなくなっている
        kept, saved = datetime.fromisoformat(created), max(path.stat().st_mtime for path in files)
        if files and saved < kept.timestamp():
            result[target] = kept.astimezone(), datetime.fromtimestamp(saved).astimezone(), token
    return result


def own_paths(root, target):
    return [ws.safe(root, name) for name in ws.inventory(root, target) if name.startswith(target+"/")]


def drop(store, target):
    """要らなくなった自動保存を消す。"""
    with store.access(write=True, owned=True):
        for item in [i for i in listing(store.root, target) if i["kind"] == "AutoSave"]:
            retire(store.root, item["id"])


def retire(root, token):
    expired = ws.safe(root, BASE+token)
    retired = expired.with_name(".expired-"+token)
    expired.rename(retired)
    shutil.rmtree(retired)


def candidate(store, target, token, kind, palettes=None):
    """palettes は、まだ保存していない共通パレット。保存済みのものがなければ使う。"""
    before = ws.inventory(store.root, target)
    after = read(store.root, target, token, kind)
    files = {p: raw for p, raw in before.items() if not p.startswith(target+"/")}
    files.update(after)
    if target+"/Editor.json" in after:
        binding = ws.checked(after[target+"/Editor.json"], "Editor").get("palette", {})
        if binding.get("name"):
            key = "Palettes/"+binding["name"]+".json"
            path, unsaved = ws.safe(store.root, key), (palettes or {}).get(binding["name"])
            files[key] = encode(unsaved) if unsaved and not path.exists() else path.read_bytes()
    doc = ws.from_files(files, target)
    if doc.readonly:
        raise Problem(doc.readonly, target, 5)
    changes = {p: after.get(p) for p in sorted(set(after) | {k for k in before if k.startswith(target+"/")})
               if before.get(p) != after.get(p)}
    return doc, changes, before


def command(store, target, name, options, owned=False):
    dry = options.get("dry-run", False)
    with store.access(write=name != "backups" and not dry, owned=owned):
        current = store.read(target, allow_broken_editor=True)
        if name == "backups":
            return dict(items=listing(store.root, target))
        if name == "backup":
            if current.readonly:
                raise Problem(current.readonly, target, 5)
            return dict(id=capture(store.root, target))
        if current.readonly:
            raise Problem(current.readonly, target, 5)
        token = options["id"]
        kind = "Backup" if name == "restore" else "AutoSave"
        doc, changes, before = candidate(store, target, token, kind)
        revision = ws.digest(current.revision, doc.revision)
        op_hash = ws.digest(name, target, "id", token)
        if options.get("expect-revision", revision) != revision or options.get("expect-operation-hash", op_hash) != op_hash:
            raise Problem("EXTERNAL_MODIFICATION", target, 6)
        from .storage import changed_pixels
        data = dict(changed=bool(changes), dryRun=dry, committed=False, requiresConfirmation=True,
                    createdFiles=[k for k in changes if k not in before],
                    modifiedFiles=[k for k in changes if k in before and changes[k] is not None],
                    deletedFiles=[k for k in changes if changes[k] is None],
                    revision=revision, operationHash=op_hash, changedPixels=changed_pixels(current, doc),
                    addedElements=sorted(doc.nodes.keys()-current.nodes.keys()), affectedElements=list(doc.nodes) if changes else [],
                    operationCount=1)
        if not dry:
            if not options.get("confirm"):
                exc = Problem("CONFIRMATION_REQUIRED", "復元には確認が必要です", 7)
                exc.details = data
                raise exc
            if changes:
                def verify():
                    store.check(target, current.revision)
                    if candidate(store, target, token, kind)[0].revision != doc.revision:
                        raise Problem("EXTERNAL_MODIFICATION", target, 6)
                save_files(store.root, changes, verify)
                data.update(committed=True, revision=store.read(target).revision)
        return data
