"""CLI と GUI が共有する正式保存と 1 操作の適用。"""

from dataclasses import replace

from ..core.images import IMAGE_OPS, PALETTE_OPS
from ..core.checks import inspect
from ..core.motion import track
from ..core.model import Problem
from ..core.structure import edit
from .sessions import Session


def open_session(storage, target):
    with storage.access():
        doc = storage.read(target, allow_broken_editor=True)
        return Session(replace(doc, palettes=storage.palettes()), importer=storage.import_image)


def save_session(storage, session, backup=True):
    with storage.access(write=True, owned=True):
        storage.persist(session, backup=backup)


def apply(storage, target, raw, options, *, create=False, warnings=None, owned=False):
    image = options.get("image")
    dry = options.get("dry-run", False)
    operations, op_hash = storage.operation(target, image, raw)
    new = any(op["type"] == "CreateSprite" for op in operations)
    made = [operations[0].get(k) for k in ("kind", "name", "memo")] if new else []
    if new:
        made[0] = made[0] or "CompositeSprite"
    if create:
        op_hash = storage.create_hash(target, *made)
    if new and len(operations) != 1:
        raise Problem("INVALID_ARGUMENT", "CreateSprite は単独で指定してください", 2)
    with storage.access(write=not dry, owned=owned):
        if not new:
            batch = storage.batch(target, operations, options, raw)
            op_hash = batch.hash
        if options.get("expect-operation-hash", op_hash) != op_hash:
            raise Problem("EXTERNAL_MODIFICATION", "操作内容が変更されています", 6)
        base = storage.blank(target, *made) if new else batch.base
        if new and options.get("expect-revision", base.revision) != base.revision:
            raise Problem("EXTERNAL_MODIFICATION", "読み取り中に変更されました", 6)
        session = Session(base)
        session.check_editable()
        doc = base
        screen = (base.preview.get("width", 384), base.preview.get("height", 216))
        required = False
        ids = []
        for i, op in enumerate(operations if not new else ()):
            if op["type"] in (set(IMAGE_OPS)-set(PALETTE_OPS)) | {"SetPixel", "ExtractPalette"}:
                op.setdefault("image", image)
            maps = []
            try:
                doc, needs = edit(doc, op, screen, maps, batch.ctx)
            except Problem as exc:
                exc.index = i
                raise
            ids.extend(dict(operationIndex=i, idMap=m) for m in maps)
            required |= needs
        session.doc = doc
        if new:
            changes = {f"{target}/{target.split('/')[-1]}.json": b""}
            if base.editor:
                changes[target+"/Editor.json"] = b""
            pixels = 0
        else:
            issues = inspect(doc, unused=False)
            changes, pixels = batch.plan(session)
            if warnings is not None:
                notes = [("EDIT_WARNING", m) for m in batch.ctx["warnings"]]
                notes += [("EDIT_WARNING" if code == "ORPHAN_TRACK" else code, m) for code, m in issues]
                warnings.extend(dict(code=code, message=m) for code, m in dict.fromkeys(notes))
        if warnings and options.get("strict"):
            raise Problem("STRICT_WARNING", warnings[0]["message"])
        changed = bool(changes)
        created = [n for n in changes if new or n in batch.outputs]
        removed = [n for n in changes if changes[n] is None]
        touched = {n.split("/")[-1][:-4] for n in changes if n.endswith(".png")}
        motion_names = {n for n in base.animations.keys() | doc.animations.keys()
                        if base.animations.get(n) != doc.animations.get(n)}
        affected = [k for k in dict.fromkeys([*base.nodes, *doc.nodes])
                    if (base.nodes.get(k) != doc.nodes.get(k) or
                        any(track(base.animations.get(n, {"tracks": []}), k) !=
                            track(doc.animations.get(n, {"tracks": []}), k) for n in motion_names) or
                        doc.nodes.get(k, {}).get("image") in touched or
                        (k in base.locks.get("elements", ())) != (k in doc.locks.get("elements", ())))]
        result = dict(dryRun=dry, changed=changed, operationCount=len(operations),
                      createdFiles=created, deletedFiles=removed,
                      modifiedFiles=[p for p in changes if p not in created + removed],
                      addedElements=[k for k in doc.nodes if k not in base.nodes],
                      affectedElements=affected if changed else [], changedPixels=pixels,
                      requiresConfirmation=required, revision=base.revision if new else batch.revision,
                      operationHash=op_hash, committed=False)
        if ids:
            result["idMaps"] = ids
        old, now = ({g["id"]: g for g in d.groups} for d in (base, doc))
        if old != now:
            result["affectedStateGroups"] = [k for k in dict.fromkeys([*old, *now]) if old.get(k) != now.get(k)]
        if doc.particle:
            old, now = ({b["id"]: b for b in d.definition["behaviors"]} for d in (base, doc))
            result["affectedBehaviors"] = [k for k in dict.fromkeys([*old, *now]) if old.get(k) != now.get(k)]
        if required and not dry and not options.get("confirm"):
            error = Problem("CONFIRMATION_REQUIRED", "確認が必要です", 7)
            error.details = result
            raise error
        if options.keys() & {"preview", "before", "diff", "diff-mode", "background-image", "background",
                             "pixel-snap", "screen", "scale", "filter", "blend-mode", "behavior", "time", "seed",
                             "emitter", "origin"}:
            from .preview import previews
            seed = previews(storage, base, doc, options)
            if seed is not None:
                result["seed"] = seed
        if not dry and changed:
            if new:
                session.base = storage.create(base)
            else:
                result["revision"] = batch.save(changes, backup=not options.get("no-backup"))
            result.update(committed=True, revision=session.base.revision if new else result["revision"])
        return result
