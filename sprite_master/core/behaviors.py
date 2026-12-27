"""挙動とエミッターの編集。省略項目の補完、参照の更新、保存書式の正規化を行う。"""

from copy import deepcopy
from dataclasses import replace

from .colors import canonical as hex8, valid
from .model import Problem

OPS = """AddBehavior SetBehavior RenameBehavior DuplicateBehavior RemoveBehavior ReorderBehavior
AddEmitter SetEmitter RenameEmitter DuplicateEmitter RemoveEmitter ReorderEmitter""".split()
# 親子関係・全体合成・イベントを持たないため、パーティクルでは使えない操作。
COMPOSITE_ONLY = """ReparentElement SetGroupOpacity SetBlendMode AddEvent UpdateEvent RemoveEvent
MoveEvent CopyEvents ReorderEvent ClearEvents""".split()
PART = ("id", "image", "size", "pivot", "rotation", "scale", "color", "flipX", "flipY")
# 部分更新でも内容を混ぜず、指定値で全体を置き換える項目。
WHOLE = ("shape", "animation")
SIX = {"duration", "warmupTime", "startTime", "endTime", "rate", "time", "lifetime", "scale", "drag",
       "scaleOverLife", "animation", "pivot"}


def span(value):
    return dict(min=value, max=value)


def new_behavior(spec):
    base = dict(id=None, duration=1, loop=False, warmupTime=0, simulationSpace="Local",
                random=dict(mode="Time", seed=0), emitters=[])
    result = merge(base, {k: v for k, v in spec.items() if k != "emitters"})
    result["emitters"] = [new_emitter(e) for e in spec.get("emitters", [])]
    return result


def new_emitter(spec):
    base = dict(
        id=None, elementId=None, blendMode="Alpha",
        emission=dict(startTime=0, endTime=None, rate=10, bursts=[]),
        offset=dict(x=0, y=0), shape=dict(type="Point"),
        initial=dict(lifetime=span(1), directionMode="Fixed", direction=90, spread=0, speed=span(50),
                     rotation=span(0), angularVelocity=span(0), scale=span(1), color=span("#FFFFFFFF")),
        forces=dict(gravity=dict(x=0, y=0), drag=span(0), radialAcceleration=span(0), tangentialAcceleration=span(0)),
        orientation="Free", scaleOverLife=[], colorOverLife=[], animation=None)
    return merge(base, spec)


def merge(old, values):
    result = dict(old)
    for key, value in values.items():
        if key == "animation" and value:
            value = dict(name=None, mode="Once", speed=1, randomStart=False) | value
        elif key == "shape" and value["type"] == "Circle":
            value = dict(type="Circle", innerRadius=0) | value
        elif key not in WHOLE and isinstance(value, dict) and isinstance(old.get(key), dict):
            value = merge(old[key], value)
        result[key] = deepcopy(value)
    return result


def tidy(value, digits=4, key=None):
    from .structure import rounded

    if key in SIX:
        digits = 6
    if isinstance(value, dict):
        return {k: tidy(v, digits, k) for k, v in value.items()}
    if isinstance(value, list):
        return [tidy(v, digits) for v in value]
    if isinstance(value, str):
        return hex8(value) if valid(value) else value
    if value is None or isinstance(value, bool):
        return value
    return rounded(value, digits)


def _behavior(data):
    """名前と説明は色や数値とみなさず、空なら項目ごと除く。"""
    texts = {k: data[k] for k in ("name", "memo") if data.get(k)}
    return dict(id=data["id"]) | texts | tidy({k: v for k, v in data.items() if k not in ("id", "name", "memo")})


def canonical(definition):
    """計算に使う値と保存後の値が同じになるよう、読み込みと編集の直後に適用する。"""
    return definition | dict(elements=[tidy(e) for e in definition["elements"]],
                             behaviors=[_behavior(b) for b in definition["behaviors"]])


def find(items, key, code):
    for item in items:
        if item["id"] == key:
            return item
    raise Problem(code, str(key))


def _free(items, key):
    if key.lower() in {i["id"].lower() for i in items}:
        raise Problem("DUPLICATE_ID", key)


def users(doc, element=None, animation=None):
    """パーツまたはアニメーションを使うエミッターとトラックの一覧。"""
    result = []
    for b in doc.definition["behaviors"]:
        for e in b["emitters"]:
            if element is not None and e["elementId"] == element or (
                    animation is not None and e["animation"] and e["animation"]["name"] == animation):
                result.append(f"{b['id']}/{e['id']}")
    if element is not None:
        result += [name for name, anim in doc.animations.items()
                   if any(row["elementId"] == element for row in anim["tracks"])]
    return result


def allow(doc, op):
    """種類に合わない操作と項目を、変更を始める前に拒否する。"""
    kind = op["type"]
    if not doc.particle:
        if kind in OPS:
            raise Problem("UNSUPPORTED_TARGET", f"{kind} はパーティクル専用です")
        return
    if kind in COMPOSITE_ONLY:
        raise Problem("UNSUPPORTED_TARGET", f"{kind} はパーティクルでは使えません")
    if kind in ("AddElement", "SetElement"):
        extra = [k for k in op.get("element", op.get("values")) if k not in PART]
        if extra:
            raise Problem("UNSUPPORTED_TARGET", "パーツにない項目です " + "、".join(extra))
    if (kind == "AddElement" and not op["element"].get("image")) or (kind == "SetElementImage" and not op["image"]):
        raise Problem("IMAGE_NOT_FOUND", "パーツには画像が必要です")
    used = []
    if kind == "RemoveElement":
        used = users(doc, element=op["elementId"])
        code = "ELEMENT_IN_USE"
    elif kind == "DeleteAnimation":
        used = users(doc, animation=op["animation"])
        code = "ANIMATION_IN_USE"
    if used:
        raise Problem(code, "使用中のため削除できません " + "、".join(used))


def follow(doc, op):
    """パーツとアニメーションの改名をエミッターの参照へ反映する。"""
    kind = op["type"]
    if not doc.particle or kind not in ("RenameElement", "RenameAnimation"):
        return doc
    definition = deepcopy(doc.definition)
    for b in definition["behaviors"]:
        for e in b["emitters"]:
            if kind == "RenameElement" and e["elementId"] == op["elementId"]:
                e["elementId"] = op["newId"]
            if kind == "RenameAnimation" and e["animation"] and e["animation"]["name"] == op["animation"]:
                e["animation"]["name"] = op["newName"]
    return replace(doc, definition=definition)


def change(doc, op, ctx):
    kind = op["type"]
    definition = deepcopy(doc.definition)
    behaviors = definition["behaviors"]
    if kind == "AddBehavior":
        _free(behaviors, op["behavior"]["id"])
        behaviors.append(new_behavior(op["behavior"]))
    else:
        behavior = find(behaviors, op["behaviorId"], "BEHAVIOR_NOT_FOUND")
        items, item, code, maker = behaviors, behavior, "BEHAVIOR_NOT_FOUND", "behavior"
        if kind.endswith("Emitter"):
            items, code, maker = behavior["emitters"], "EMITTER_NOT_FOUND", "emitter"
            item = None if kind == "AddEmitter" else find(items, op["emitterId"], code)
        if kind == "AddEmitter":
            _free(items, op["emitter"]["id"])
            items.append(new_emitter(op["emitter"]))
        elif kind.startswith("Set"):
            items[items.index(item)] = merge(item, op["values"])
        elif kind.startswith("Rename"):
            _free([i for i in items if i is not item], op["newId"])
            item["id"] = op["newId"]
            if maker == "emitter":
                ctx.setdefault("warnings", []).append(
                    f"{behavior['id']}/{op['newId']} の乱数の割り当てが変わり、個々の粒子の動きが変わります")
        elif kind.startswith("Duplicate"):
            if "targetBehaviorId" in op:
                items = find(behaviors, op["targetBehaviorId"], "BEHAVIOR_NOT_FOUND")["emitters"]
            _free(items, op["newId"])
            copy = deepcopy(item) | dict(id=op["newId"])
            copy.pop("name", None)          # 元と区別できるように、名前なしにする
            items.append(copy)
        elif kind.startswith("Remove"):
            items.remove(item)
        else:
            if op["index"] >= len(items):
                raise Problem("INVALID_INDEX", "並び順の位置が範囲外です")
            items.remove(item)
            items.insert(int(op["index"]), item)
    return replace(doc, definition=canonical(definition)), kind.startswith("Remove")
