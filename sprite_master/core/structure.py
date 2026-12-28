"""基本姿勢の構造編集。元スナップショットには書き込まない。"""

import math
from decimal import Decimal, ROUND_HALF_UP
from copy import deepcopy
from dataclasses import replace

import numpy as np

from .colors import canonical
from .model import Problem, described
from .scene import Scene, pair, xy

from . import behaviors, field_locks, states, time_edit, maintenance
from .motion import used, track
from .images import IMAGE_OPS, change

STRUCTURE = """SetPixel CreateSprite SetGroupOpacity SetBlendMode SetDescription AddElement SetElement
RemoveElement RenameElement ReparentElement ReorderElement SetElementImage DuplicateElement
DuplicateElements MakeImageUnique LockElement UnlockElement LockImage UnlockImage""".split()

OPERATIONS = STRUCTURE + IMAGE_OPS + time_edit.TIME_OPS + maintenance.OPS + maintenance.PATH_OPS + behaviors.OPS + states.OPS


def initial(spec, images, priority=0, particle=False):
    image = spec.get("image")
    h, w = images[image].shape[:2] if image in images else (0, 0)
    if particle:
        return dict(id=None, image=None, size=dict(width=w, height=h), pivot=dict(x=.5, y=.5), rotation=0,
                    scale=1, color="#FFFFFFFF", flipX=False, flipY=False) | spec
    return dict(parentId=None, image=None, size=dict(width=w, height=h),
                anchor=dict(x=.5, y=.5), pivot=dict(x=.5, y=.5), position=dict(x=0, y=0),
                rotation=0, scale=1, color="#FFFFFFFF", visible=True, flipX=False,
                flipY=False, priority=priority) | spec


def _unique(key, taken):
    candidate = key + "_Copy"
    n = 2
    while candidate.lower() in taken:
        candidate = f"{key}_Copy{n}"
        n += 1
    return candidate


def _duplicate(doc, op, mappings):
    key = op["elementId"]
    many = op["type"] == "DuplicateElements"
    count = int(op.get("count", 1))
    maximum = doc.project.get("limits", {}).get("maxElements", 4096)
    if len(doc.elements) + count > maximum or op.get("digits", 1) > 255:
        raise Problem("LIMIT_EXCEEDED", "複製数または桁数の上限を超えています")
    branch = set(doc.branch(key)) if op.get("includeChildren") else {key}
    if set(op.get("idMap", {})) - (branch - {key}):
        raise Problem("INVALID_ARGUMENT", "idMap は子孫だけ指定できます")
    originals = [e for e in doc.elements if e["id"] in branch]
    taken = {k.lower() for k in doc.nodes}
    names = {k.lower() for k in doc.images}
    for i in range(count):
        new = (op["idPrefix"] + str(int(op.get("startIndex", 0)) + i).zfill(int(op.get("digits", 1)))
               if many else op["newId"])
        ids = {key: new, **op.get("idMap", {})}
        for name in ids.values():
            if name.lower() in taken:
                raise Problem("DUPLICATE_ID", name)
            taken.add(name.lower())
        for e in originals:
            old = e["id"]
            if old not in ids:
                ids[old] = _unique(old, taken)
                taken.add(ids[old].lower())
        copies = {}
        for e in originals:
            clone = deepcopy(e)
            clone["id"] = ids[e["id"]]
            if "parentId" in e:
                clone["parentId"] = ids.get(e["parentId"], e["parentId"])
            image = e["image"]
            if image and op.get("copyImages"):
                if image not in copies:
                    copies[image] = _unique(image, names)
                    names.add(copies[image].lower())
                    doc.images[copies[image]] = doc.images[image]
                clone["image"] = copies[image]
            doc.elements.append(clone)
        mappings.append(ids)


def reparent(doc, key, parent, screen, keep):
    if parent is not None and parent not in doc.nodes:
        raise Problem("PARENT_NOT_FOUND", parent)
    if parent in doc.branch(key):
        raise Problem("CIRCULAR_REFERENCE", key)
    e = doc.nodes[key]
    if keep and parent != e["parentId"]:
        poses = Scene(doc, *screen, pixel_snap=False).poses
        dest, old = poses[parent], poses[key]
        if not dest.scale:
            raise Problem("ZERO_PARENT_SCALE", "親の拡縮が 0 です。相対値維持を選択してください")
        local = np.linalg.solve(dest.matrix, old.matrix)
        e["position"] = pair(local[:2, 2] - dest.anchor(e))
        e["scale"] = old.scale / dest.scale
        if e["scale"]:
            # 反転の偶奇を維持し、元の回転に一番近い周回で表す。
            linear = local[:2, :2] / e["scale"]
            e["flipY"] = bool((np.linalg.det(linear) < 0) != e["flipX"])
            angle = math.degrees(math.atan2(*linear[::-1, 0])) - 180 * e["flipX"]
            e["rotation"] += (angle - e["rotation"] + 180) % 360 - 180
    e["parentId"] = parent


def rounded(value, digits):
    if not math.isfinite(value):
        raise Problem("INVALID_NUMBER", "有限な値を指定してください")
    if float(value).is_integer():
        return int(value)
    number = float(round_decimal(value, digits))
    return int(number) if number.is_integer() else number


def round_decimal(value, digits):
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def normalized(doc):
    if doc.particle:
        return behaviors.canonical(doc.definition)
    definition = deepcopy(doc.definition)
    for item in definition["elements"]:
        normalize(item)
    return definition


def normalize(e):
    for name in ("anchor", "pivot", "position", "size"):
        for field, value in e[name].items():
            e[name][field] = rounded(value, 6 if name in ("anchor", "pivot") else 4)
    e["rotation"] = rounded(e["rotation"], 4)
    e["scale"] = rounded(e["scale"], 6)
    e["color"] = canonical(e["color"])


def edit(source, op, screen, mappings, context=None):
    """新しい状態と確認が必要かを返す。操作ごとに参照索引を再構築する。"""
    known = len(mappings)
    result, confirm = _edit(source, op, screen, mappings, context)
    return field_locks.follow(result, op, mappings[known:]), confirm


def _edit(source, op, screen, mappings, context):
    kind = op["type"]
    if source.readonly:
        raise Problem(source.readonly, "読み取り専用です", 5)
    if kind not in OPERATIONS:
        raise Problem("UNKNOWN_OPERATION", "未対応の操作です")
    behaviors.allow(source, op)
    ctx = context if context is not None else {}
    if kind in behaviors.OPS:
        return behaviors.change(source, op, ctx)
    if kind in states.OPS:
        return states.change(source, op, ctx)
    if kind in maintenance.OPS:
        return maintenance.maintain(source, op, ctx)
    if kind in maintenance.PATH_OPS:
        if "relocate" not in ctx:
            raise Problem("INVALID_ARGUMENT", kind, 2)
        return ctx["relocate"](source, op), False
    if kind in time_edit.TIME_OPS:
        result, needs = time_edit.change(source, op, ctx)
        return states.follow(behaviors.follow(result, op), op), needs
    if kind in IMAGE_OPS or kind == "SetPixel":
        if kind == "DeleteImage" and op["image"] in used(source):
            raise Problem("IMAGE_IN_USE", op["image"])
        result, needs = change(source, op, ctx)
        if kind == "RenameImage":
            result = time_edit.references(source, result, op, mappings, ctx)
        return result, needs
    key = op.get("elementId")
    image = op.get("image")
    if key is not None and key not in source.nodes:
        raise Problem("ELEMENT_NOT_FOUND", key)
    if image is not None and image not in source.images:
        raise Problem("IMAGE_NOT_FOUND", image)
    if kind in ("LockElement", "UnlockElement", "LockImage", "UnlockImage"):
        group = "elements" if key else "images"
        editor = deepcopy(source.editor)
        values = editor.setdefault("locks", {}).setdefault(group, [])
        value = key or image
        unlock = kind.startswith("Unlock")
        if unlock and value in values:
            values.remove(value)
        elif not unlock and value not in values:
            values.append(value)
        if not values:
            del editor["locks"][group]
        if not editor["locks"]:
            del editor["locks"]
        return replace(source, editor=editor), unlock
    locked = set(source.locks.get("elements", ()))
    if key in locked and not kind.startswith("Duplicate"):
        raise Problem("ELEMENT_LOCKED", f"{key} のロックを解除してください", 5)
    doc = replace(source, definition=deepcopy(source.definition), images=source.images.copy())
    e = doc.nodes.get(key)
    confirm = False
    if kind == "SetGroupOpacity":
        doc.definition["useGroupOpacity"] = op["enabled"]
    elif kind == "SetBlendMode":
        doc.definition["blendMode"] = op["blendMode"]
    elif kind == "SetDescription":
        doc = replace(doc, definition=described(doc.definition, op.get("name"), op.get("memo")))
    elif kind == "AddElement":
        doc.elements.append(initial(op["element"], doc.images,
                                    doc.project.get("defaults", {}).get("elementPriority", 0), doc.particle))
    elif kind == "RemoveElement":
        branch = set(source.branch(key))
        if branch & locked:
            raise Problem("ELEMENT_LOCKED", "子孫のロックを解除してください", 5)
        confirm = len(branch) > 1
        doc.elements[:] = [n for n in doc.elements if n["id"] not in branch]
    elif kind == "RenameElement":
        e["id"] = op["newId"]
        for child in doc.elements:
            if child.get("parentId") == key:
                child["parentId"] = e["id"]
    elif kind == "ReorderElement":
        slots = [i for i, n in enumerate(doc.elements) if n.get("parentId") == e.get("parentId")]
        siblings = [doc.elements[i] for i in slots]
        if op["index"] >= len(slots):
            raise Problem("INVALID_INDEX", "兄弟内の位置が範囲外です")
        siblings.remove(e)
        siblings.insert(int(op["index"]), e)
        for index, node in zip(slots, siblings):
            doc.elements[index] = node
    elif kind == "ReparentElement":
        reparent(doc, key, op["parentId"], screen, op.get("keepWorldTransform", True))
    elif kind == "SetElement":
        e.update(deepcopy(op["values"]))
    elif kind == "SetElementImage":
        e["image"] = image
    elif kind == "MakeImageUnique":
        name = op["newName"]
        if not e["image"]:
            raise Problem("IMAGE_NOT_FOUND", key)
        if name.lower() in {k.lower() for k in doc.images}:
            raise Problem("DUPLICATE_ID", name)
        doc.images[name] = doc.images[e["image"]]
        e["image"] = name
    elif kind in ("DuplicateElement", "DuplicateElements"):
        _duplicate(doc, op, mappings)
    else:
        raise Problem("UNKNOWN_OPERATION", kind)
    doc = behaviors.follow(doc, op)
    if doc.particle:
        doc = replace(doc, definition=behaviors.canonical(doc.definition))
    # 更新前のキャッシュを次の操作に渡さない。
    if kind == "RemoveElement":
        confirm |= any(track(a, key) is not None for a in source.animations.values())
    return time_edit.references(source, replace(doc).check(), op, mappings, ctx), confirm
