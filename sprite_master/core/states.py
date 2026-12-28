"""アニメーションステート群の編集と検査。documents/15-AnimationStates.md の第 3、8、9 節に従う。"""

from copy import deepcopy
from dataclasses import replace

from .model import Problem
from .motion import FRAME, duration

OPS = """CreateStateGroup DuplicateStateGroup RenameStateGroup DeleteStateGroup SetStateGroupInfo
SetParameter RenameParameter DeleteParameter SetStateLayer DeleteStateLayer SetState RenameState DeleteState
AddTransition UpdateTransition MoveTransition DeleteTransition ArrangeStates""".split()
ANY = "*"
# 自動で置くときの間隔。ステートの箱が重ならず、間に矢印を描ける広さにする
COLUMN, ROW = 240, 120
MARKER = ("marker", "offset")


def require(ok, code, message):
    if not ok:
        raise Problem(code, str(message))


def find(items, key, code):
    found = next((item for item in items if item["id"] == key), None)
    require(found is not None, code, key)
    return found


def layer_of(group, number):
    found = next((item for item in group["layers"] if item["layer"] == number), None)
    require(found is not None, "STATE_LAYER_NOT_FOUND", number)
    return found


def group_of(doc, key):
    return find(doc.groups, key, "STATE_GROUP_NOT_FOUND")


def states_of(group):
    return {state["id"]: (layer, state) for layer in group["layers"] for state in layer["states"]}


def home(group, key):
    """ステートと、それを置いたレイヤー。"""
    found = states_of(group).get(key)
    require(found is not None, "STATE_NOT_FOUND", key)
    return found


def marker_frame(anim, transition):
    """イベントから移れるようになるフレーム。イベントがなければ None。同じ名前が複数あれば、最初のものを使う。"""
    frame = min((FRAME(e) for e in anim.get("events", []) if e["name"] == transition["marker"]), default=None)
    return None if frame is None else max(0, min(duration(anim), frame+transition.get("offset", 0)))


# --- 正規化。省略と既定値が同じものは、項目ごと除く

def _named(item, *head):
    return {k: item[k] for k in head} | {k: item[k] for k in ("name", "memo") if item.get(k)}


def _number(value):
    from .structure import rounded

    return value if isinstance(value, bool) else rounded(value, 6)


def _parameter(item):
    result = _named(item, "id") | dict(type=item["type"])
    if item.get("default"):
        result["default"] = _number(item["default"])
    if item.get("holdFrames"):
        result["holdFrames"] = int(item["holdFrames"])
    return result


def _state(item):
    result = _named(item, "id") | dict(animation=item.get("animation"))
    if item.get("loop") and result["animation"] is not None:
        result["loop"] = True
    if item.get("signals"):
        result["signals"] = [dict(marker=s["marker"], parameter=s["parameter"]) for s in item["signals"]]
    return result | {k: int(item[k]) for k in ("x", "y") if k in item}


def _transition(item):
    result = {"from": item["from"], "to": item["to"], "when": item.get("when", "Immediate")}
    if result["when"] == "Marker" and "marker" in item:
        result["marker"] = item["marker"]
        if item.get("offset"):
            result["offset"] = int(item["offset"])
    result["blend"] = int(item.get("blend", 0))
    if item.get("conditions"):
        result["conditions"] = [{k: _number(c[k]) if k == "value" else c[k]
                                 for k in ("parameter", "compare", "value") if k in c} for c in item["conditions"]]
    return result


def _group(item):
    return _named(item, "id") | dict(
        parameters=[_parameter(p) for p in item.get("parameters", [])],
        layers=sorted((dict(layer=int(row["layer"])) | ({"name": row["name"]} if row.get("name") else {}) |
                       dict(initial=row.get("initial"), states=[_state(s) for s in row.get("states", [])],
                            transitions=[_transition(t) for t in row.get("transitions", [])])
                       for row in item["layers"]), key=lambda row: row["layer"]))


def canonical(data):
    return [_group(item) for item in data["groups"]]


def document(groups):
    """Animation.json に保存する内容。"""
    return dict(type="AnimationStates", formatVersion=1, groups=groups)


# --- 検査

def _unique(items, code="DUPLICATE_ID"):
    seen = set()
    for key in items:
        name = str(key).lower()
        require(name not in seen, code, f"{key} が重複しています")
        seen.add(name)


def _conditions(group, transition, place):
    kinds = {p["id"]: p["type"] for p in group["parameters"]}
    for item in transition.get("conditions", []):
        key = item["parameter"]
        require(key in kinds, "PARAMETER_NOT_FOUND", f"{place} の条件 {key}")
        shape = ("Trigger" if "value" not in item and "compare" not in item else
                 "Bool" if isinstance(item.get("value"), bool) and "compare" not in item else
                 "Number" if "compare" in item and "value" in item and not isinstance(item["value"], bool) else None)
        require(shape == kinds[key], "INVALID_CONDITION", f"{place} の条件が {key}（{kinds[key]}）に合いません")


def _errors(group):
    name = group["id"]
    _unique(p["id"] for p in group["parameters"])
    _unique((row["layer"] for row in group["layers"]), "DUPLICATE_LAYER")
    _unique(s["id"] for row in group["layers"] for s in row["states"])
    for item in group["parameters"]:
        default = item.get("default")
        fits = default is None or (item["type"] != "Trigger" and isinstance(default, bool) == (item["type"] == "Bool"))
        require(fits and ("holdFrames" not in item or item["type"] == "Trigger"),
                "INVALID_PARAMETER", f"{name}/{item['id']} の既定値か期限が {item['type']} に合いません")
    kinds = {p["id"]: p["type"] for p in group["parameters"]}
    every, used = states_of(group), {}
    for row in group["layers"]:
        own = {s["id"]: s for s in row["states"]}
        require(row["initial"] in own if own else row["initial"] is None, "STATE_NOT_FOUND",
                f"{name} のレイヤー {row['layer']} の最初のステート {row['initial']}")
        for state in row["states"]:
            anim = state["animation"]
            if anim is not None:
                require(used.setdefault(anim, row["layer"]) == row["layer"], "ANIMATION_LAYER_CONFLICT",
                        f"{name} のアニメーション {anim} は、違うレイヤーで使えません")
            for signal in state.get("signals", []):
                require(kinds.get(signal["parameter"]) is not None, "PARAMETER_NOT_FOUND",
                        f"{name}/{state['id']} の変数をオンにする操作の対象 {signal['parameter']}")
                require(kinds[signal["parameter"]] == "Trigger", "INVALID_SIGNAL",
                        f"{name}/{state['id']} の変数をオンにする操作の対象 {signal['parameter']} は Trigger ではありません")
        for index, item in enumerate(row["transitions"]):
            place = f"{name} のレイヤー {row['layer']} の遷移 {index}"
            for key in [item["to"]] if item["from"] == ANY else [item["from"], item["to"]]:
                require(key in every, "STATE_NOT_FOUND", f"{place} の {key}")
                require(key in own, "INVALID_TRANSITION", f"{place} の {key} は、違うレイヤーのステートです")
            require(item["when"] != "Marker" or item.get("marker"), "INVALID_TRANSITION", f"{place} にアニメーションイベントの指定が必要です")
            require(item["blend"] >= 0 or own[item["to"]]["animation"] is not None, "INVALID_BLEND",
                    f"{place} は「なし」へ移るため、つなぐ長さを 0 以上にしてください")
            _conditions(group, item, place)


def leads(source, item):
    """あるステートから、その遷移を使えるか。"""
    return item["from"] == source or item["from"] == ANY and item["to"] != source


def reachable(row):
    pending, found = [row["initial"]] if row["states"] else [], set()
    while pending:
        key = pending.pop()
        if key not in found:
            found.add(key)
            pending += [t["to"] for t in row["transitions"] if leads(key, t)]
    return found


def _endless(doc, row):
    """時間が進まないまま、条件なしで回り続ける遷移の番号。"""
    own = {s["id"]: s for s in row["states"]}
    free = {i: t for i, t in enumerate(row["transitions"]) if not t.get("conditions")}

    def instant(before, item):
        if item["when"] == "Immediate":
            return True
        anim = doc.animations.get(own[before["to"]]["animation"])
        if anim is None:
            return item["when"] == "End"
        return before["blend"] >= 0 and (duration(anim) if item["when"] == "End" else marker_frame(anim, item)) == 0

    after = {i: [j for j, item in free.items() if leads(before["to"], item) and instant(before, item)]
             for i, before in free.items()}
    result = []
    for start in free:
        pending, seen = list(after[start]), set()
        while pending:
            key = pending.pop()
            if key not in seen:
                seen.add(key)
                pending += after[key]
        if start in seen:
            result.append(start)
    return result


def _warnings(doc, group):
    name, issues, used, received = group["id"], [], set(), set()
    for row in group["layers"]:
        for item in row["transitions"]:
            received |= {c["parameter"] for c in item.get("conditions", [])}
    for row in group["layers"]:
        found = reachable(row)
        for state in row["states"]:
            place, key = f"{name}/{state['id']}", state["animation"]
            anim = doc.animations.get(key)
            if key is not None and anim is None:
                issues.append(("STATE_ANIMATION_MISSING", f"{place} のアニメーション {key} がありません"))
            names = {e["name"] for e in (anim or {}).get("events", [])}
            marks = [("変数をオンにする操作", s["marker"]) for s in state.get("signals", [])]
            marks += [(f"{t['to']} への遷移", t["marker"]) for t in row["transitions"]
                      if t["from"] == state["id"] and t["when"] == "Marker"]
            # アニメーションがなければ、イベントがないことは重ねて知らせない
            if key is None or anim is not None:
                issues += [("MARKER_MISSING", f"{place} の{title}に使うアニメーションイベント {mark} がありません")
                           for title, mark in marks if mark not in names]
            for signal in state.get("signals", []):
                used.add(signal["parameter"])
                if signal["parameter"] not in received:
                    issues.append(("UNUSED_SIGNAL", f"{place} の変数 {signal['parameter']} を使う遷移がありません"))
            if state["id"] not in found:
                issues.append(("UNUSED_STATE", f"{place} へ移る遷移がありません。ゲームが直接再生するステートなら、このままで構いません"))
        for item in row["transitions"]:
            if item["from"] == ANY and item["when"] == "Marker" and not any(
                    e["name"] == item["marker"] for s in row["states"]
                    for e in doc.animations.get(s["animation"], {}).get("events", [])):
                issues.append(("MARKER_MISSING", f"{name} の {item['to']} への遷移に使うアニメーションイベント {item['marker']} がありません"))
        issues += [("ENDLESS_TRANSITION", f"{name} のレイヤー {row['layer']} の遷移 {i} は、時間が進まないまま回り続けます")
                   for i in _endless(doc, row)]
    issues += [("UNUSED_PARAMETER", f"{name} のパラメータ {p['id']} は使われていません")
               for p in group["parameters"] if p["id"] not in used | received]
    return issues


def validate(doc):
    if not doc.groups:
        return []
    require(not doc.particle, "UNSUPPORTED_TARGET", "アニメーションステート群は複合スプライト専用です")
    _unique(g["id"] for g in doc.groups)
    issues = []
    for group in doc.groups:
        _errors(group)
        issues += _warnings(doc, group)
    return list(dict.fromkeys(issues))


def users(doc, animation):
    """アニメーションを使うステートの一覧。"""
    return [f"{group['id']}/{key}" for group in doc.groups for key, (_, state) in states_of(group).items()
            if state["animation"] == animation]


def follow(doc, op):
    """アニメーションの改名を、ステートの参照へ反映する。"""
    if op["type"] != "RenameAnimation" or not users(doc, op["animation"]):
        return doc
    groups = deepcopy(doc.groups)
    for group in groups:
        for _, state in states_of(group).values():
            if state["animation"] == op["animation"]:
                state["animation"] = op["newName"]
    return replace(doc, groups=groups)


def rename_marker(doc, animation, name, new):
    """イベントの改名に合わせて、使う側の名前も変える操作と、変わる場所の説明。自動では行わず、画面で尋ねるために使う。"""
    places, commands = [], []

    def has(state, mark):
        return any(e["name"] == mark for e in doc.animations.get(state["animation"], {}).get("events", []))

    for group in doc.groups:
        for row in group["layers"]:
            own = {s["id"]: s for s in row["states"]}
            using = {key for key, state in own.items() if state["animation"] == animation}
            for key in own:
                signals = own[key].get("signals", [])
                if key in using and any(s["marker"] == name for s in signals):
                    places.append(f"{group['id']}/{key} の変数をオンにする操作")
                    changed = [s | dict(marker=new) if s["marker"] == name else s for s in signals]
                    commands.append(dict(type="SetState", groupId=group["id"], state=dict(id=key, signals=changed)))
            for index, item in enumerate(row["transitions"]):
                # 「どのステートからでも」が使うイベントは、ほかのアニメーションも使っていれば変えない
                every = using and not any(has(own[key], name) for key in own.keys()-using)
                if item.get("marker") == name and (item["from"] in using or item["from"] == ANY and every):
                    places.append(f"{group['id']} の {item['from']} から {item['to']} への遷移")
                    commands.append(dict(type="UpdateTransition", groupId=group["id"], layer=row["layer"], index=index,
                                         values=dict(marker=new)))
    return places, commands


# --- 図の位置

def arrange(row):
    """最初のステートからの遷移の数を列に、同じ列の中の並びを行にする。"""
    order, pending = {}, [(row["initial"], 0)] if row["states"] else []
    while pending:
        key, depth = pending.pop(0)
        if key not in order:
            order[key] = depth
            pending += [(t["to"], depth+1) for t in row["transitions"] if t["from"] == key]
    last = max(order.values(), default=-1)
    rows = {}
    for state in row["states"]:
        # たどれないステートは、右端の列にまとめる
        column = order.get(state["id"], last+1)
        state["x"], state["y"] = column*COLUMN, rows.get(column, 0)*ROW
        rows[column] = rows.get(column, 0)+1


def _place(row, state):
    """ほかのステートに重ならない場所を、左上から順に探す。"""
    others = [s for s in row["states"] if s is not state and "x" in s and "y" in s]
    cell = 0
    while True:
        # 4 列ごとに折り返す
        x, y = cell % 4*COLUMN, cell//4*ROW
        if all(abs(s["x"]-x) >= COLUMN or abs(s["y"]-y) >= ROW for s in others):
            state["x"], state["y"] = x, y
            return
        cell += 1


def _place_all(row):
    if all("x" not in s and "y" not in s for s in row["states"]):
        arrange(row)
    for state in row["states"]:
        if "x" not in state or "y" not in state:
            given = {k: state.pop(k) for k in ("x", "y") if k in state}
            _place(row, state)
            state.update(given)


# --- 操作

def _merge(old, values):
    """指定した項目だけを替える。null は項目を除く。animation の null は「なし」を表す値として残す。"""
    result = old | deepcopy(values)
    return {k: v for k, v in result.items() if v is not None or k == "animation"}


def _users_of(group, key):
    result = [f"{state['id']} の変数をオンにする操作" for _, state in states_of(group).values()
              if any(s["parameter"] == key for s in state.get("signals", []))]
    return result + [f"{t['from']} から {t['to']} への遷移" for row in group["layers"] for t in row["transitions"]
                     if any(c["parameter"] == key for c in t.get("conditions", []))]


def _free(items, key, itself=None):
    require(key.lower() not in {i["id"].lower() for i in items if i is not itself}, "DUPLICATE_ID", key)


def _set_parameter(group, spec):
    old = next((p for p in group["parameters"] if p["id"] == spec["id"]), None)
    if old is None:
        require("type" in spec, "INVALID_PARAMETER", f"新しいパラメータ {spec['id']} には type が必要です")
        group["parameters"].append(_merge({}, spec))
        return
    changed = spec.get("type", old["type"]) != old["type"]
    kept = {k: v for k, v in old.items() if not (changed and k in ("default", "holdFrames"))}
    group["parameters"][group["parameters"].index(old)] = _merge(kept, spec)


def _set_layer(group, op):
    number = op["layer"]
    row = next((r for r in group["layers"] if r["layer"] == number), None)
    if row is None:
        row = dict(layer=number, initial=None, states=[], transitions=[])
        group["layers"].append(row)
    if "newLayer" in op:
        require(op["newLayer"] == number or all(r["layer"] != op["newLayer"] for r in group["layers"]),
                "DUPLICATE_LAYER", op["newLayer"])
        row["layer"] = op["newLayer"]
    for key in ("name", "initial"):
        if key in op:
            row[key] = op[key]


def _set_state(group, op):
    spec = op["state"]
    found = states_of(group).get(spec["id"])
    if found is None:
        require("layer" in op, "INVALID_ARGUMENT", f"新しいステート {spec['id']} には layer が必要です")
        row = layer_of(group, op["layer"])
        state = _merge(dict(id=None, animation=None), spec)
        row["states"].append(state)
        row["initial"] = row["initial"] or spec["id"]
        _place_all(row)
        return
    row, old = found
    require(op.get("layer", row["layer"]) == row["layer"], "INVALID_ARGUMENT",
            f"{spec['id']} はレイヤー {row['layer']} にあります。ほかのレイヤーへは移せません")
    row["states"][row["states"].index(old)] = _merge(old, spec)


def _edit_state(group, op, ctx):
    key = op["stateId"]
    row, state = home(group, key)
    if op["type"] == "RenameState":
        _free([s for _, s in states_of(group).values()], op["newId"], state)
        state["id"] = op["newId"]
        for item in row["transitions"]:
            item.update({k: op["newId"] for k in ("from", "to") if item[k] == key})
        if row["initial"] == key:
            row["initial"] = op["newId"]
        return False
    linked = [t for t in row["transitions"] if key in (t["from"], t["to"])]
    row["transitions"] = [t for t in row["transitions"] if key not in (t["from"], t["to"])]
    row["states"].remove(state)
    if row["initial"] == key:
        row["initial"] = row["states"][0]["id"] if row["states"] else None
        if row["initial"]:
            ctx.setdefault("warnings", []).append(f"レイヤー {row['layer']} の最初のステートを {row['initial']} に変えました")
    return bool(linked)


def _edit_transition(group, op):
    kind = op["type"]
    if kind == "AddTransition":
        row, _ = home(group, op["transition"]["to"])
        index = int(op.get("index", len(row["transitions"])))
        require(index <= len(row["transitions"]), "INVALID_INDEX", "優先順の位置が範囲外です")
        row["transitions"].insert(index, _merge(dict(when="Immediate", blend=0), op["transition"]))
        return
    items = layer_of(group, op["layer"])["transitions"]
    index = int(op["index"])
    require(max(index, op.get("toIndex", 0)) < len(items), "INVALID_INDEX", "優先順の位置が範囲外です")
    if kind == "UpdateTransition":
        items[index] = _merge(items[index], op["values"])
        return
    item = items.pop(index)
    if kind == "MoveTransition":
        items.insert(int(op["toIndex"]), item)


def change(doc, op, ctx):
    """新しい状態と、確認が必要かを返す。"""
    require(not doc.particle, "UNSUPPORTED_TARGET", f"{op['type']} は複合スプライト専用です")
    kind, groups, confirm = op["type"], deepcopy(doc.groups), False
    if kind == "CreateStateGroup":
        _free(groups, op["group"]["id"])
        group = _group(dict(layers=[dict(layer=0)]) | op["group"])
        for row in group["layers"]:
            if row["initial"] is None and row["states"]:
                row["initial"] = row["states"][0]["id"]
            _place_all(row)
        groups.append(group)
    else:
        group = find(groups, op["groupId"], "STATE_GROUP_NOT_FOUND")
        if kind == "DuplicateStateGroup":
            _free(groups, op["newId"])
            copy = deepcopy(group) | dict(id=op["newId"])
            copy.pop("name", None)          # 元と区別できるように、名前なしにする
            groups.append(copy)
        elif kind == "RenameStateGroup":
            _free(groups, op["newId"], group)
            group["id"] = op["newId"]
        elif kind == "DeleteStateGroup":
            groups.remove(group)
            confirm = True
        elif kind == "SetStateGroupInfo":
            group.update({k: op[k] for k in ("name", "memo") if k in op})
        elif kind == "SetParameter":
            _set_parameter(group, op["parameter"])
        elif kind == "RenameParameter":
            item = find(group["parameters"], op["parameterId"], "PARAMETER_NOT_FOUND")
            _free(group["parameters"], op["newId"], item)
            item["id"] = op["newId"]
            for row in group["layers"]:
                for owner in [*row["states"], *row["transitions"]]:
                    for link in owner.get("signals", []) + owner.get("conditions", []):
                        if link["parameter"] == op["parameterId"]:
                            link["parameter"] = op["newId"]
        elif kind == "DeleteParameter":
            item = find(group["parameters"], op["parameterId"], "PARAMETER_NOT_FOUND")
            using = _users_of(group, item["id"])
            require(not using, "PARAMETER_IN_USE", "使用中のため削除できません " + "、".join(using))
            group["parameters"].remove(item)
        elif kind == "SetStateLayer":
            _set_layer(group, op)
        elif kind == "DeleteStateLayer":
            row = layer_of(group, op["layer"])
            group["layers"].remove(row)
            confirm = bool(row["states"])
        elif kind == "SetState":
            _set_state(group, op)
        elif kind in ("RenameState", "DeleteState"):
            confirm = _edit_state(group, op, ctx)
        elif kind == "ArrangeStates":
            for row in [layer_of(group, op["layer"])] if "layer" in op else group["layers"]:
                arrange(row)
        else:
            _edit_transition(group, op)
    result = replace(doc, groups=[_group(g) for g in groups])
    validate(result)
    return result, confirm
