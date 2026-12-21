"""制作データの整理は操作直前の参照を使う。"""

from dataclasses import replace

from . import time_edit
from .model import Problem
from .motion import used, validate
from .images import change

OPS = ["SetProject", "SetEditor", "ResetEditor", "ReplaceElementReferences",
       "RemoveOrphanTracks", "DeleteUnusedImages", "Normalize"]
PATH_OPS = ["DuplicateSprite", "RenameSprite"]


def merge(old, updates):
    result = old.copy()
    for key, value in updates.items():
        result[key] = merge(old.get(key, {}), value) if isinstance(value, dict) else value
    return result


def maintain(doc, op, ctx):
    kind = op["type"]
    if kind == "SetProject":
        project = merge(doc.project or dict(type="Project", formatVersion=1), op["values"])
        from .atlas import limits
        limits(project)
        result = replace(doc, project=project).check()
        validate(result)
        return result, False
    if kind == "SetEditor":
        return replace(doc, editor=merge(doc.editor, op["values"])), False
    if kind == "ResetEditor":
        return replace(doc, editor={}), True
    if kind == "Normalize":
        ctx["normalize"] = True
        return doc, False
    if kind == "DeleteUnusedImages":
        names = sorted(doc.images.keys()-used(doc))
        for name in names:
            doc, _ = change(doc, dict(type="DeleteImage", image=name), ctx)
        return doc, bool(names)
    source = op.get("sourceElementId")
    if source and (source in doc.nodes or op["targetElementId"] not in doc.nodes):
        raise Problem("INVALID_REFERENCE", source)
    confirm = False
    for name in [op["animation"]] if "animation" in op else doc.animations:
        if name not in doc.animations:
            raise Problem("ANIMATION_NOT_FOUND", name)
        for row in doc.animations[name]["tracks"]:
            key = row["elementId"]
            if key in doc.nodes or (source and source != key):
                continue
            repair = dict(animation=name, elementId=key, type="RemoveTrack")
            if source:
                repair.update(type="SetTrackTarget", targetElementId=op["targetElementId"])
            doc, overwrite = time_edit.change(doc, repair, ctx)
            confirm |= overwrite or not source
    return doc, confirm
