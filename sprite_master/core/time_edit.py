"""時間編集の仮適用。元のキーとイベントを退避してから衝突を判定する。"""

from copy import deepcopy
from dataclasses import replace

from .colors import VERSION, canonical as hex8
from .model import Problem, described
from .motion import CONTINUOUS, FIELDS, FRAME, as_key, base, duration, extent, sample, track, validate

TIME_OPS = """CreateAnimation DuplicateAnimation RenameAnimation SetAnimationDescription DeleteAnimation SetDuration
ClearAnimation SetTrackTarget RemoveTrack AddKey SetKey SetKeys UpdateKey RemoveKey MoveKey
CopyKeys PasteKeys MirrorKeys SetEase InsertFrames DeleteFrames ShiftKeys AddEvent UpdateEvent
RemoveEvent MoveEvent CopyEvents ReorderEvent ClearEvents""".split()


def require(ok, code, message):
    if not ok:
        raise Problem(code, str(message))


def canonical(anim):
    from .structure import rounded

    result = deepcopy(anim)
    rows = []
    for row in result["tracks"]:
        for prop in FIELDS:
            if not row.get(prop):
                row.pop(prop, None)
                continue
            for key in row[prop]:
                if prop in CONTINUOUS:
                    key.setdefault("ease", "Step" if prop == "size" else "Linear")
                if prop == "rotation":
                    key.setdefault("direction", 0)
                if prop == "color":
                    key["value"] = hex8(key["value"])
                elif prop in CONTINUOUS:
                    for field in key.keys()-{"ease", "frame", "direction"}:
                        key[field] = rounded(key[field], 6 if prop == "scale" else 4)
        if len(row) > 1:
            rows.append(row)
    result["tracks"] = rows
    if result.get("events"):
        result["events"].sort(key=FRAME)
    else:
        result.pop("events", None)
    return result


def writable(doc, key):
    if key in doc.locks.get("elements", []):
        raise Problem("ELEMENT_LOCKED", f"{key} のロックを解除してください", 5)


def target(doc, anim, key):
    writable(doc, key)
    row = track(anim, key)
    if row is None:
        require(key in doc.nodes, "ELEMENT_NOT_FOUND", key)
        row = dict(elementId=key)
        anim["tracks"].append(row)
    return row


def put(doc, row, prop, keys, kind="PasteKeys"):
    prior = {k["frame"]: k for k in row.get(prop, [])}
    seen = set()
    confirm = False
    for entry in keys:
        k = entry.copy()
        f = k["frame"]
        require(f >= 0, "INVALID_FRAME", f)
        require(f not in seen, "KEY_ALREADY_EXISTS", f)
        seen.add(f)
        old = prior.get(f, {})
        if kind == "AddKey":
            require(not old, "KEY_ALREADY_EXISTS", f)
        if kind == "UpdateKey":
            require(old, "KEY_NOT_FOUND", f)
        if old and kind not in ("UpdateKey", "SetKey", "SetKeys"):
            confirm = True
        if prop in CONTINUOUS:
            default = "Step" if prop == "size" else doc.project.get("defaults", {}).get("animationEase", "Linear")
            k.setdefault("ease", old.get("ease", default))
        if prop == "rotation":
            k.setdefault("direction", old.get("direction", 0))
        prior[f] = k
    row[prop] = sorted(prior.values(), key=FRAME)
    return confirm


def frames(doc, anim, op):
    start, count = op["frame"], op["count"]
    all_rows = op["scope"] == "All"
    ids = set(op.get("elementIds", []))
    require((all_rows and "elementIds" not in op) or
            (not all_rows and ids and ids <= doc.nodes.keys()), "INVALID_SCOPE", "対象要素が不正です")
    deleting = op["type"] == "DeleteFrames"
    if deleting:
        require(start+count-1 <= duration(anim), "INVALID_FRAME", "削除範囲が尺を超えます")
    shift = -count if deleting else count

    def move(items):
        return [k if FRAME(k) < start else dict(k, frame=FRAME(k)+shift)
                for k in items if not deleting or not start <= FRAME(k) < start+count]

    for row in anim["tracks"]:
        if all_rows or row["elementId"] in ids:
            for prop in row.keys()-{"elementId"}:
                result = move(row[prop])
                if row[prop] != result:
                    writable(doc, row["elementId"])
                    row[prop] = result
    if all_rows:
        anim["events"] = move(anim.get("events", []))
        if "durationFrames" in anim:
            anim["durationFrames"] = max(0, anim["durationFrames"]+shift)


def event_edit(anim, op, dest):
    items = anim.setdefault("events", [])
    kind = op["type"]
    if kind == "ClearEvents":
        items.clear()
    elif kind == "AddEvent":
        items.append(op["event"])
    elif kind == "CopyEvents":
        require(op["from"] <= op["to"], "INVALID_FRAME", "範囲が逆順です")
        copied = [dict(e, frame=e["frame"]-op["from"]+op["toFrame"])
                  for e in items if op["from"] <= FRAME(e) <= op["to"]]
        dest.setdefault("events", []).extend(copied)
    else:
        indices = [i for i, e in enumerate(items) if FRAME(e) == op["frame"]]
        require(op["index"] < len(indices), "EVENT_NOT_FOUND", op["index"])
        index = indices[op["index"]]
        e = items[index]
        require(op.get("expectedName", e["name"]) == e["name"], "EVENT_NAME_MISMATCH", e["name"])
        if kind == "UpdateEvent":
            e.update(op["values"])
        elif kind == "RemoveEvent":
            items.pop(index)
        elif kind == "MoveEvent":
            items.append(dict(items.pop(index), frame=op["toFrame"]))
        else:
            require(op["toIndex"] < len(indices), "INVALID_INDEX", op["toIndex"])
            items.insert(indices[op["toIndex"]], items.pop(index))


def mirror(doc, anim, op, ctx):
    source = op["sourceElementId"]
    original = deepcopy(track(anim, source))
    require(original and source in doc.nodes, "TRACK_NOT_FOUND", source)
    end, wrap = duration(anim), op.get("wrap", False)
    half, generate = op.get("halfCycle"), op.get("generateEndKey")
    require(not wrap or end > 0, "INVALID_DURATION", "尺 0 で周回できません")
    require(not (half and "offsetFrames" in op) and (wrap or not (half or generate)),
            "INVALID_ARGUMENT", "周回指定を確認してください")
    offset = end//2 if half else op.get("offsetFrames", 0)
    dst = op["targetElementId"]
    require(dst in doc.nodes, "ELEMENT_NOT_FOUND", dst)
    row = target(doc, anim, dst)
    confirm = False
    for prop in FIELDS:
        if prop not in original:
            continue
        keys = original[prop]
        initial = base(doc.nodes[source], prop)
        if wrap and sample(prop, keys, initial, 0) != sample(prop, keys, initial, end):
            ctx.setdefault("warnings", []).append(f"{source} {prop} の先頭と終端が異なります")
        moved = []
        for k in keys:
            if wrap and FRAME(k) == end:
                continue
            frame = FRAME(k)+offset
            item = dict(k, frame=frame % end if wrap else frame)
            if prop == "position":
                item["x"] *= -1
            if prop == "rotation":
                item["value"] *= -1
                item["direction"] = -item.get("direction", 0)
            moved.append(item)
        if moved:
            confirm |= put(doc, row, prop, moved)
            if generate:
                first = sample(prop, row[prop], base(doc.nodes[dst], prop), 0)
                confirm |= put(doc, row, prop, [as_key(prop, end, first)])
    return confirm


def edit_keys(doc, anim, op, ctx):
    kind, key, prop = op["type"], op["elementId"], op.get("property")
    row = track(anim, key)
    if kind in ("CopyKeys", "ShiftKeys"):
        require(row and op["from"] <= op["to"], "INVALID_RANGE", key)
        pairs = [(p, k) for p in ([prop] if prop else FIELDS) for k in row.get(p, [])
                 if op["from"] <= FRAME(k) <= op["to"]]
        require(pairs, "KEY_NOT_FOUND", key)
        if kind == "CopyKeys":
            ctx.setdefault("key_buffers", {})[op["buffer"]] = deepcopy(pairs)
            return False
        writable(doc, key)
        for p, k in pairs:
            row[p].remove(k)
        offset = op["offsetFrames"]
    elif kind == "PasteKeys":
        pairs = ctx.get("key_buffers", {}).get(op["buffer"])
        require(pairs, "BUFFER_NOT_FOUND", op["buffer"])
        offset = op["frame"]-min(FRAME(k) for _, k in pairs)
        row = target(doc, anim, key)
    else:
        writable(doc, key)
        if kind in ("RemoveTrack", "SetTrackTarget"):
            require(row, "TRACK_NOT_FOUND", key)
            anim["tracks"].remove(row)
            if kind == "RemoveTrack":
                return False
            dst = op["targetElementId"]
            require(dst in doc.nodes, "ELEMENT_NOT_FOUND", dst)
            pairs = [(p, k) for p in FIELDS for k in row.get(p, [])]
            row = target(doc, anim, dst)
            offset = 0
        else:
            row = target(doc, anim, key)
            if kind in ("SetKeys", "SetKey", "AddKey", "UpdateKey"):
                return put(doc, row, prop, op["keys"] if kind == "SetKeys" else [op["key"]], kind)
            item = next((k for k in row.get(prop, []) if FRAME(k) == op["frame"]), None)
            require(item, "KEY_NOT_FOUND", op["frame"])
            if kind == "SetEase":
                item["ease"] = op["ease"]
                return False
            row[prop].remove(item)
            if kind == "RemoveKey":
                return False
            return put(doc, row, prop, [dict(item, frame=op["toFrame"])])
    confirm = False
    for p in FIELDS:
        keys = [dict(k, frame=FRAME(k)+offset) for name, k in pairs if name == p]
        if keys:
            confirm |= put(doc, row, p, keys)
    return confirm


def change(doc, op, ctx):
    kind, name = op["type"], op["animation"]
    motions = doc.animations.copy()
    confirm = False
    if kind == "CreateAnimation":
        require(name not in motions, "ALREADY_EXISTS", name)
        anim = dict(type="Animation", formatVersion=VERSION, tracks=[])
        if "durationFrames" in op:
            anim["durationFrames"] = op["durationFrames"]
        motions[name] = described(anim, op.get("name"), op.get("memo"))
    else:
        require(name in motions, "ANIMATION_NOT_FOUND", name)
        anim = motions[name] = deepcopy(motions[name])
        if kind in ("DuplicateAnimation", "RenameAnimation"):
            new = op["newName"]
            require(new.lower() not in {k.lower() for k in motions}, "ALREADY_EXISTS", new)
            if kind == "RenameAnimation":
                del motions[name]
            else:
                anim = described(anim, "")          # 元と区別できるように、名前なしにする
            motions[new] = anim
        elif kind == "SetAnimationDescription":
            motions[name] = described(anim, op.get("name"), op.get("memo"))
        elif kind in ("DeleteAnimation", "ClearAnimation"):
            for row in anim["tracks"]:
                writable(doc, row["elementId"])
            if kind == "DeleteAnimation":
                del motions[name]
                confirm = True
            else:
                anim["tracks"].clear()
                anim.pop("events", None)
        elif kind == "SetDuration":
            if op["durationFrames"] is None:
                anim.pop("durationFrames", None)
            else:
                anim["durationFrames"] = op["durationFrames"]
        elif kind.endswith("Frames"):
            frames(doc, anim, op)
        elif "Event" in kind:
            dst = op.get("targetAnimation", name)
            require(dst in motions, "ANIMATION_NOT_FOUND", dst)
            if dst != name:
                motions[dst] = deepcopy(motions[dst])
            event_edit(anim, op, motions[dst])
        elif kind == "MirrorKeys":
            confirm = mirror(doc, anim, op, ctx)
        else:
            confirm = edit_keys(doc, anim, op, ctx)
    for n, item in motions.items():
        if item is doc.animations.get(n):
            continue
        if kind != "SetDuration" and duration(item) < extent(item):
            item["durationFrames"] = extent(item)
            confirm = True
        motions[n] = canonical(item)
    result = replace(doc, animations=motions)
    validate(result)
    return result, confirm


def references(before, after, op, mappings, ctx):
    kind = op["type"]
    if not before.animations:
        return after
    motions = after.animations.copy()
    reused = after.nodes.keys()-before.nodes.keys()
    for name, anim in before.animations.items():
        for row in anim["tracks"]:
            if row["elementId"] in reused:
                ctx.setdefault("warnings", []).append(f"{name} の既存キーが再び有効になります")
        if kind not in ("RenameElement", "RenameImage") and not op.get("copyKeys"):
            continue
        copy = deepcopy(anim)
        for row in copy["tracks"]:
            if kind == "RenameElement" and row["elementId"] == op["elementId"]:
                row["elementId"] = op["newId"]
            if kind == "RenameImage":
                for k in row.get("image", []):
                    if k["value"] == op["image"]:
                        k["value"] = op["newName"]
        if op.get("copyKeys"):
            for ids in mappings:
                for row in anim["tracks"]:
                    key = row["elementId"]
                    if key in ids:
                        copy["tracks"].append(dict(deepcopy(row), elementId=ids[key]))
        if copy != anim:
            motions[name] = copy
    result = replace(after, animations=motions)
    validate(result)
    return result
