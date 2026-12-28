"""外部アトラスと仮出力を元画像への代替参照なしで読む。"""

from pathlib import Path
import struct

from . import workspace as ws
from .delivery import absolute
from .png_io import decode, encode
from .transactions import save_files
from .generations import encode as dump
from ..core import states
from ..core.atlas import limits, unpack
from ..core.checks import inspect
from ..core.model import Problem, Snapshot


def parse(target, files, project, warnings, importing=False):
    data = ws.definition(files[Path(target).name+".json"])
    cfg = project.get("limits", {})
    if "atlas_image" in data:
        table = ws.checked(files[data["atlas_rects"]+".json"], "SpriteAtlas")
        raw = files[data["atlas_image"]+".png"]
        if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n":
            raise Problem("INVALID_IMAGE", target)
        w, h = struct.unpack(">II", raw[16:24])
        side, maximum = limits(project)
        if max(w, h) > maximum:
            raise Problem("ATLAS_READ_LIMIT_EXCEEDED", target)
        if max(w, h) > side:
            warnings.append(dict(code="ATLAS_OUTPUT_LIMIT_WARNING", message=target))
        rects = table["rects"]
        unpadded = len(rects) == 1 and (rects[0]["x"], rects[0]["y"]) == (0, 0)
        if any(n % 8 for n in (w, h)) or (
                not unpadded and table.get("sizeMode") == "PowerOfTwo" and any(n & (n-1) for n in (w, h))):
            raise Problem("INVALID_ATLAS", target)
        images = unpack(decode(raw, {}, False), table)
        if importing and any(a.shape[1] > cfg.get("maxImageWidth", 2048) or
                             a.shape[0] > cfg.get("maxImageHeight", 2048) for a in images.values()):
            raise Problem("LIMIT_EXCEEDED", target)
    else:
        images = {Path(k).stem: decode(v, cfg) for k, v in files.items() if k.startswith("Elements/")}
    motions = {Path(k).stem: ws.checked(v, "Animation") for k, v in files.items() if k.startswith("Animations/")}
    groups = states.canonical(ws.checked(files[ws.STATES], "AnimationStates")) if ws.STATES in files and ws.states_path(target) else []
    doc = Snapshot(target, data, images, {}, project, ws.revision(files), motions, "ATLAS_READ_ONLY", groups=groups).check()
    warnings.extend(dict(code="MISSING_ELEMENT" if code == "ORPHAN_TRACK" else code, message=m)
                    for code, m in inspect(doc, unused=False))
    return doc


def load(path, root, warnings, importing=False):
    path = absolute(path)
    folder = path.parent
    if path.suffix != ".json":
        raise Problem("INVALID_ATLAS", str(path))
    files = {path.name: path.read_bytes()}
    data = ws.definition(files[path.name])
    if "atlas_image" not in data:
        raise Problem("INVALID_ATLAS", path.name)
    for k, ext in (("atlas_image", ".png"), ("atlas_rects", ".json")):
        name = data[k]+ext
        files[name] = ws.safe(folder, name).read_bytes()
    for item in ws.safe(folder, "Animations").glob("*.json"):
        key = "Animations/"+item.name
        files[key] = ws.safe(folder, key).read_bytes()
    if ws.states_path(path.stem) and ws.safe(folder, ws.STATES).exists():
        files[ws.STATES] = ws.safe(folder, ws.STATES).read_bytes()
    project = ws.project_of(ws.project_files(root))
    return parse(path.stem, files, project, warnings, importing), files


def import_atlas(store, target, opts, warnings, owned=False):
    dry = opts.get("dry-run", False)
    path = opts["atlas"]
    with store.access(write=not dry, owned=owned):
        blank = store.blank(target)
        doc, files = load(path, store.root, warnings, True)
        if opts.get("strict") and warnings:
            raise Problem("STRICT_WARNING", warnings[0]["message"])
        op_hash = ws.digest("import", target, "atlas", path, ws.revision(files))
        if (opts.get("expect-revision", blank.revision) != blank.revision or
                opts.get("expect-operation-hash", op_hash) != op_hash):
            raise Problem("EXTERNAL_MODIFICATION", target, 6)
        definition = dict(doc.definition)
        del definition["atlas_image"], definition["atlas_rects"]
        changes = {target+"/"+Path(target).name+".json": dump(definition)}
        for name, pixels in doc.images.items():
            changes[f"{target}/Elements/{name}.png"] = encode(pixels)
        changes.update({target+"/"+k: ws.upgraded(v, "Animation") for k, v in files.items()
                        if k.startswith("Animations/")})
        if doc.groups and ws.states_path(target):
            changes[ws.states_path(target)] = files[ws.STATES]
        if blank.editor:
            changes[target+"/Editor.json"] = dump(blank.editor)
        rev = blank.revision
        if not dry:
            def guard():
                if store.blank(target).revision != blank.revision or load(path, store.root, [], True)[1] != files:
                    raise Problem("EXTERNAL_MODIFICATION", target, 6)
            save_files(store.root, changes, guard, backup=False)
            rev = store.read(target).revision
        return dict(createdFiles=list(changes), modifiedFiles=[], deletedFiles=[], addedElements=list(doc.nodes),
                    affectedElements=list(doc.nodes), changedPixels=sum(a.size//4 for a in doc.images.values()),
                    committed=not dry, dryRun=dry, operationCount=1, requiresConfirmation=False,
                    revision=rev, operationHash=op_hash, changed=True)
