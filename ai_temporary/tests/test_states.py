"""アニメーションステート群。形式、切り替えの計算、検証、操作、保存。documents/15-AnimationStates.md に従う。"""

from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import sys

import pytest

from sprite_master.adapters import generations
from sprite_master.adapters.atlas_io import import_atlas
from sprite_master.adapters.json_io import load_schema
from sprite_master.adapters.storage import Storage
from sprite_master.adapters.workspace import checked, inventory
from sprite_master.application.exporting import export
from sprite_master.application.editing import apply, open_session, save_session
from sprite_master.bootstrap import main
from sprite_master.core import states
from sprite_master.core.checks import inspect
from sprite_master.core.model import Problem
from sprite_master.core.motion import evaluate
from sprite_master.core.state_play import Machine, Trial
from test_p2 import ops, work
from test_p8_files import contents

SPEC = Path(__file__).resolve().parents[2]/"documents"/"15-AnimationStates.md"
EVENT = json.loads(re.search(r"^```json\n(.*?)```", SPEC.read_text("utf-8"), re.M | re.S)[1])["groups"][0]
G = dict(groupId="Event")


def go(source, target, *conditions, when="Immediate", blend=0, **extra):
    return {"from": source, "to": target, "when": when, "blend": blend, "conditions": list(conditions)} | extra


def on(key, value=True):
    return dict(parameter=key, value=value)


# 第 6 節の、2D アクションゲームの操作キャラクター
GAME = dict(
    id="Game", parameters=[
        dict(id="Walking", type="Bool"), dict(id="Grounded", type="Bool", default=True),
        dict(id="Attack", type="Trigger", holdFrames=10), dict(id="Jump", type="Trigger")],
    layers=[dict(layer=0, states=[
        dict(id="Idle", animation="Idle", loop=True), dict(id="Walk", animation="Walk", loop=True),
        dict(id="Attack", animation="Attack"), dict(id="Jump", animation="Jump")],
        transitions=[
            go("Idle", "Jump", dict(parameter="Jump")), go("Idle", "Attack", dict(parameter="Attack")),
            go("Idle", "Walk", on("Walking")), go("Walk", "Jump", dict(parameter="Jump")),
            go("Walk", "Attack", dict(parameter="Attack")), go("Walk", "Idle", on("Walking", False)),
            go("Attack", "Idle", when="End"), go("Jump", "Attack", dict(parameter="Attack")),
            go("Jump", "Idle", on("Grounded"), when="End")])])


def animation(name, length, *events, **tracks):
    """events は (フレーム, 名前)。tracks は Dot の項目ごとのキー。"""
    act = dict(animation=name)
    result = [dict(type="CreateAnimation", durationFrames=length, **act)]
    result += [dict(type="AddEvent", event=dict(frame=f, name=n, value=""), **act) for f, n in events]
    return result+[dict(type="SetKeys", elementId="Dot", property=p, keys=keys, **act) for p, keys in tracks.items()]


def line(length, stop):
    return [dict(frame=0, x=0, y=0), dict(frame=length, x=stop, y=0)]


@pytest.fixture
def store(work):
    result = Storage(work)
    items = [*animation("Idle", 60, position=line(60, 60)),
             *animation("Walk", 36, (0, "踏み出し"), (9, "足音"), (27, "足音"), (36, "一周")),
             *animation("Jump", 48, (12, "腕上げ"), (42, "着地"), position=line(48, 480)),
             *animation("Attack", 30, (15, "命中"), (21, "振り切り"),
                        rotation=[dict(frame=0, value=0), dict(frame=30, value=30)])]
    apply(result, "Mini", ops(*items, dict(type="CreateStateGroup", group=EVENT),
                              dict(type="CreateStateGroup", group=GAME)), {})
    return result


def run(store, *operations, **options):
    return apply(store, "Mini", ops(*operations), options)


def refuse(store, code, *operations, target="Mini", status=3, **options):
    before = contents(store.root, target)
    with pytest.raises(Problem) as exc:
        apply(store, target, ops(*operations), options)
    assert (exc.value.code, exc.value.status) == (code, status), exc.value
    assert contents(store.root, target) == before


def group(store, key="Event"):
    return states.group_of(store.read("Mini"), key)


def answer(store, capsys, monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["sm", *map(str, args), "--root", str(store.root), "--json"])
    code = main()
    result = checked(capsys.readouterr().out.encode(), "CommandResult")
    assert result["exitCode"] == code
    return result


def brief(log):
    return [(e["frame"], e["layer"], e["name"] if e["type"] == "Event" else (e["from"], e["to"])) for e in log]


def steps(machine, total, step):
    log, done = [], 0
    while done < total:
        size = min(step, total-done)
        log += machine.update(size)
        done = round(done+size, 6)
    return log


# --- 第 11 節の検算

TIMELINE = [(12, 0, "腕上げ"), (12, 1, ("Empty", "AirAttack")), (27, 1, "命中"), (33, 1, "振り切り"),
            (33, 0, ("JumpAttack", "Idle")), (33, 1, ("AirAttack", "Empty"))]


@pytest.mark.parametrize("step", [100, 60, 7, 1, .7, 1/3])
def test_timeline(store, step):
    machine = Machine(store.read("Mini"), "Event", "JumpAttack")
    assert brief(steps(machine, 100, step)) == TIMELINE
    assert machine.settled == 53 and [i.state["id"] for i in machine.layers] == ["Idle", "Empty"]


def test_timeline_details(store):
    machine = Machine(store.read("Mini"), "Event", "JumpAttack")
    machine.update(22)
    body, arm = machine.layers
    assert (arm.state["id"], arm.position(22), arm.clip.rate(22)) == ("AirAttack", 10, .5)
    # 回転は 10 度まで進み、割合 0.5 で重なる。位置は下のレイヤーのジャンプのまま
    pose = machine.pose().nodes["Dot"]
    assert pose["rotation"] == pytest.approx(5) and pose["position"] == dict(x=pytest.approx(220), y=0)
    machine.update(21)
    assert (body.state["id"], body.position(43), body.clip.rate(43)) == ("Idle", 10, .5)
    # 前のジャンプも動き続け、43 フレーム目の 430 と、待機の 10 の中間になる
    pose = machine.pose().nodes["Dot"]
    assert pose["position"]["x"] == pytest.approx(220)
    # 攻撃は 31 フレーム目に当たるため、最後の 30 度から半分だけ戻る
    assert pose["rotation"] == pytest.approx(15)
    assert machine.settled is None
    machine.update(10)
    assert machine.settled == 53 and machine.pose().nodes["Dot"]["rotation"] == 0


def test_pose_same_as_evaluate(store):
    doc = store.read("Mini")
    machine = Machine(doc, "Event", "JumpAttack")
    machine.update(7.5)
    assert machine.pose().elements == evaluate(doc, "Jump", 7.5).elements


def test_negative_blend(store):
    machine = Machine(store.read("Mini"), "Game", "Jump")
    machine.update(10)
    machine.play("Idle", -20)
    assert machine.pose().nodes["Dot"]["position"]["x"] == 100
    machine.update(10)
    # ジャンプは 100 の姿で止まり、待機は 0 フレーム目で待つ
    assert machine.layers[0].position(machine.now) == 0
    assert machine.pose().nodes["Dot"]["position"]["x"] == pytest.approx(50)
    machine.update(15)
    assert machine.pose().nodes["Dot"]["position"]["x"] == pytest.approx(5)


def test_blend_chain(store):
    """つなぐ途中で次へ移っても、姿が飛ばない。"""
    machine = Machine(store.read("Mini"), "Game", "Jump")
    machine.update(20)
    for name in ("Idle", "Jump", "Idle", "Jump", "Idle", "Jump", "Idle"):
        before = machine.pose().nodes["Dot"]["position"]["x"]
        machine.play(name, 200)
        assert machine.pose().nodes["Dot"]["position"]["x"] == pytest.approx(before, abs=1)
        machine.update(1)


def test_trial(store):
    """1 つの遷移の前後だけの再生。条件とほかの遷移は使わない。"""
    doc = store.read("Mini")
    x = lambda trial, frame: trial.pose(frame).nodes["Dot"]["position"]["x"]
    trial = Trial(doc, "Game", 0, go("Idle", "Jump", on("Walking"), blend=10), "Idle", 40)
    assert (trial.at, trial.start, trial.begin, trial.end) == (40, 40, 10, 80)
    assert [x(trial, frame) for frame in (10, 40, 80)] == pytest.approx([10, 40, 400])
    # 本番の再生と、つなぐ途中の姿も同じ
    machine = Machine(doc, "Game")
    machine.update(40)
    machine.play("Jump", 10)
    machine.update(4)
    assert trial.pose(44).elements == machine.pose().elements
    # 元の動きが 30 フレームより短いところで移るときは、ループの前の周から示す
    early = Trial(doc, "Game", 0, go("Idle", "Jump"), "Idle", 10)
    assert early.begin == -20 and x(early, -20) == pytest.approx(40)
    # ループしないものは、始まりから示す
    ended = Trial(doc, "Game", 0, go("Jump", "Idle", when="End", blend=-6), "Jump")
    assert (ended.at, ended.start, ended.begin, ended.end) == (48, 54, 18, 84)
    marked = Trial(doc, "Game", 0, go("Jump", "Idle", when="Marker", marker="腕上げ", offset=3), "Jump")
    assert (marked.marker, marked.at, marked.begin) == (12, 15, 0)
    assert Trial(doc, "Game", 0, go("Jump", "Idle", when="Marker", marker="ない"), "Jump").at is None
    # 「なし」へ移るときは遅らせない
    empty = Trial(doc, "Event", 1, go("AirAttack", "Empty", when="Marker", marker="振り切り", blend=20), "AirAttack")
    assert (empty.at, empty.end) == (21, 71)
    # 腕は放し、体は待機を続ける
    dot = empty.pose(71).nodes["Dot"]
    assert dot["rotation"] == 0 and dot["position"]["x"] == 11


# --- 切り替えの決まり

def test_game(store):
    machine = Machine(store.read("Mini"), "Game")
    machine.set("Walking")
    assert brief(machine.update(36)) == [
        (0, 0, ("Idle", "Walk")), (0, 0, "踏み出し"), (9, 0, "足音"), (27, 0, "足音"), (36, 0, "一周"), (36, 0, "踏み出し")]
    machine.set("Walking", False)
    machine.set("Grounded", False)
    machine.set("Jump")
    # 歩きをやめるより、先に並べたジャンプを優先する
    assert brief(machine.update(100))[0] == (36, 0, ("Walk", "Jump"))
    # 尺に達しても、接地までは最後の姿で待つ
    assert machine.layers[0].position(machine.now) == 48 and machine.settled == 84
    machine.set("Grounded")
    assert brief(machine.update(1)) == [(136, 0, ("Jump", "Idle"))]


def test_start_event(store):
    """始めた時刻のイベントも、最初の更新で 1 回だけ返す。"""
    machine = Machine(store.read("Mini"), "Game", "Walk")
    machine.set("Walking")
    assert brief(machine.update(0)) == [(0, 0, "踏み出し")] and machine.update(5) == []
    machine.play("Walk", -3)
    assert brief(machine.update(4)) == [(8, 0, "踏み出し")]


def test_trigger_limit(store):
    machine = Machine(store.read("Mini"), "Game", "Attack")
    machine.update(15)
    machine.set("Attack")
    machine.update(30)
    # 10 フレームで消えるため、待機に戻っても攻撃しない
    assert machine.layers[0].state["id"] == "Idle" and not machine.values["Attack"]
    machine = Machine(store.read("Mini"), "Game", "Attack")
    machine.update(21)
    machine.set("Attack")
    assert brief(machine.update(9)) == [(21, 0, "振り切り"), (30, 0, ("Attack", "Idle")), (30, 0, ("Idle", "Attack"))][1:]
    assert not machine.values["Attack"] and not machine.limits


def test_any_and_numbers(store):
    data = dict(id="N", parameters=[dict(id="Speed", type="Number", default=1)], layers=[dict(
        layer=3, initial="A", states=[dict(id="A"), dict(id="B"), dict(id="C")],
        transitions=[go("A", "B", dict(parameter="Speed", compare="Greater", value=3)),
                     go("*", "C", dict(parameter="Speed", compare="GreaterOrEqual", value=9))])])
    run(store, dict(type="CreateStateGroup", group=data))
    machine = Machine(store.read("Mini"), "N")
    machine.set("Speed", 3)
    assert machine.update(1) == []
    machine.set("Speed", 9)
    # 「どのステートからでも」を先に調べ、移った後は自分へ移り直さない
    assert brief(machine.update(5)) == [(1, 3, ("A", "C"))]
    for bad in (True, float("nan"), "3"):
        with pytest.raises(Problem):
            machine.set("Speed", bad)


def test_same_trigger_for_layers(store):
    """同じ時刻では、どのレイヤーも同じ値で調べる。"""
    row = lambda n, a, b: dict(layer=n, states=[dict(id=a), dict(id=b)], transitions=[go(a, b, dict(parameter="T"))])
    run(store, dict(type="CreateStateGroup", group=dict(
        id="Two", parameters=[dict(id="T", type="Trigger")], layers=[row(0, "A", "B"), row(1, "C", "D")])))
    machine = Machine(store.read("Mini"), "Two")
    machine.set("T")
    assert brief(machine.update(0)) == [(0, 0, ("A", "B")), (0, 1, ("C", "D"))]


def test_marker_offset_and_loop(store):
    run(store, dict(type="CreateStateGroup", group=dict(id="M", parameters=[dict(id="Stop", type="Bool")], layers=[dict(
        layer=0, states=[dict(id="W", animation="Walk", loop=True), dict(id="I", animation="Idle", loop=True)],
        transitions=[go("W", "I", on("Stop"), when="Marker", marker="足音", offset=3)])])))
    machine = Machine(store.read("Mini"), "M")
    machine.update(40)
    machine.set("Stop")
    # 2 周目の 9 + 3 フレーム目まで待つ
    assert brief(machine.update(30)) == [(45, 0, "足音"), (48, 0, ("W", "I"))]


def test_missing_animation(store):
    run(store, dict(type="DeleteAnimation", animation="Attack"), confirm=True)
    codes = [code for code, _ in inspect(store.read("Mini"))]
    assert codes.count("STATE_ANIMATION_MISSING") == 2
    machine = Machine(store.read("Mini"), "Game", "Attack")
    assert brief(machine.update(1)) == [(0, 0, ("Attack", "Idle"))]


def test_endless(store):
    run(store, dict(type="CreateStateGroup", group=dict(id="Loop", layers=[dict(
        layer=0, states=[dict(id="A"), dict(id="B")], transitions=[go("A", "B"), go("B", "A", when="End")])])))
    doc = store.read("Mini")
    assert [m for c, m in inspect(doc) if c == "ENDLESS_TRANSITION"] and Machine(doc, "Loop").calm is False
    machine = Machine(doc, "Loop")
    assert len(machine.update(0)) == 16 and machine.stopped == [(0, 0)]
    run(store, dict(type="UpdateTransition", groupId="Loop", layer=0, index=0, values=dict(when="Marker", marker="なし")))
    assert not [m for c, m in inspect(store.read("Mini")) if c == "ENDLESS_TRANSITION"]


# --- 形式と検証

def test_schema_and_embedded_definition():
    source = load_schema("AnimationStates")["$defs"]
    embedded = load_schema("CommandResult")["$defs"]
    names = {k: k if k.startswith("state") and k != "state" else "stateNode" if k == "state" else
             "state"+k[0].upper()+k[1:] for k in source}
    for key, value in source.items():
        text = re.sub(r'"#/\$defs/(\w+)"', lambda m: f'"#/$defs/{names[m[1]]}"', json.dumps(value))
        assert embedded[names[key]] == json.loads(text), key


def broken(change):
    data = deepcopy(EVENT)
    change(data, data["layers"][0], data["layers"][1])
    return data


@pytest.mark.parametrize("code,change", [
    ("DUPLICATE_ID", lambda g, a, b: b["states"][0].update(id="idle")),
    ("DUPLICATE_ID", lambda g, a, b: g["parameters"][0].update(id="Swung")),
    ("DUPLICATE_LAYER", lambda g, a, b: b.update(layer=0)),
    ("STATE_NOT_FOUND", lambda g, a, b: a.update(initial="No")),
    ("STATE_NOT_FOUND", lambda g, a, b: a["transitions"][0].update(to="No")),
    ("INVALID_TRANSITION", lambda g, a, b: a["transitions"][0].update(to="Empty")),
    ("PARAMETER_NOT_FOUND", lambda g, a, b: a["transitions"][0].update(conditions=[dict(parameter="No")])),
    ("PARAMETER_NOT_FOUND", lambda g, a, b: a["states"][1]["signals"][0].update(parameter="No")),
    ("INVALID_CONDITION", lambda g, a, b: a["transitions"][0].update(conditions=[on("Swung")])),
    ("INVALID_CONDITION", lambda g, a, b: g["parameters"][1].update(type="Bool")),
    ("INVALID_PARAMETER", lambda g, a, b: g["parameters"][0].update(default=True)),
    ("INVALID_PARAMETER", lambda g, a, b: g["parameters"].append(dict(id="B", type="Bool", default=1))),
    ("INVALID_PARAMETER", lambda g, a, b: g["parameters"].append(dict(id="B", type="Bool", holdFrames=1))),
    ("INVALID_BLEND", lambda g, a, b: b["transitions"][1].update(blend=-1)),
    ("ANIMATION_LAYER_CONFLICT", lambda g, a, b: b["states"][1].update(animation="Idle")),
    ("INVALID_SCHEMA", lambda g, a, b: a["transitions"][0].update(blend=601)),
    ("INVALID_SCHEMA", lambda g, a, b: a["transitions"][0].update(when="Marker")),
    ("INVALID_SCHEMA", lambda g, a, b: a.update(layer=16)),
])
def test_errors(store, code, change):
    path = store.root/"Mini"/"Animation.json"
    path.write_text(json.dumps(dict(type="AnimationStates", formatVersion=1, groups=[broken(change)])), "utf-8")
    with pytest.raises(Problem) as exc:
        store.inspect("Mini", {})
    assert exc.value.code == code, exc.value


def test_errors_by_operation(store):
    data = broken(lambda g, a, b: g["parameters"].append(dict(id="B", type="Trigger", default=True))) | dict(id="X")
    refuse(store, "INVALID_PARAMETER", dict(type="CreateStateGroup", group=data))


def test_warnings(store):
    clean = {code for code, _ in store.inspect("Mini", {})}
    # 例の JumpAttack は、ゲームが直接再生する
    assert clean == {"UNUSED_STATE"}
    run(store, dict(type="SetParameter", **G, parameter=dict(id="Spare", type="Bool")),
        dict(type="SetState", **G, layer=0, state=dict(id="Alone", animation="Walk", signals=[
            dict(marker="ない", parameter="ArmUp")])),
        dict(type="DeleteTransition", **G, layer=1, index=0))
    found = [code for code, _ in store.inspect("Mini", {})]
    assert sorted(found) == [
        "MARKER_MISSING", "UNUSED_PARAMETER", "UNUSED_SIGNAL", "UNUSED_SIGNAL", "UNUSED_STATE", "UNUSED_STATE", "UNUSED_STATE"]


def test_event_rename_keeps_marker(store):
    warnings = []
    apply(store, "Mini", ops(dict(type="UpdateEvent", animation="Attack", frame=21, index=0, values=dict(name="終わり"))),
          {}, warnings=warnings)
    assert [w["code"] for w in warnings] == ["MARKER_MISSING"]*2
    assert group(store)["layers"][1]["transitions"][1]["marker"] == "振り切り"


# --- 操作

def test_canonical_example(store):
    expected = deepcopy(EVENT)
    del expected["memo"]
    for row in expected["layers"]:
        for item in row["states"]:
            if not item.get("loop"):
                item.pop("loop", None)
        for item in row["transitions"]:
            if item.get("offset") == 0:
                del item["offset"]
    assert group(store) == expected


def test_group_operations(store):
    result = run(store, dict(type="DuplicateStateGroup", **G, newId="Second"),
                 dict(type="SetStateGroupInfo", groupId="Second", name="二つ目", memo="説明"),
                 dict(type="RenameStateGroup", groupId="Second", newId="Copy"))
    assert result["affectedStateGroups"] == ["Copy"] and result["affectedElements"] == []
    assert result["modifiedFiles"] == ["Mini/Animation.json"]
    copy = group(store, "Copy")
    assert (copy["name"], copy["memo"], copy["layers"]) == ("二つ目", "説明", group(store)["layers"])
    run(store, dict(type="SetStateGroupInfo", groupId="Copy", name=""))
    assert "name" not in group(store, "Copy")
    refuse(store, "CONFIRMATION_REQUIRED", dict(type="DeleteStateGroup", groupId="Copy"), status=7)
    refuse(store, "DUPLICATE_ID", dict(type="RenameStateGroup", groupId="Copy", newId="event"))
    refuse(store, "STATE_GROUP_NOT_FOUND", dict(type="DeleteStateGroup", groupId="No"))
    result = run(store, *(dict(type="DeleteStateGroup", groupId=g) for g in ("Event", "Game", "Copy")), confirm=True)
    assert result["deletedFiles"] == ["Mini/Animation.json"] and not (store.root/"Mini/Animation.json").exists()
    result = run(store, dict(type="CreateStateGroup", group=dict(id="New")))
    assert result["createdFiles"] == ["Mini/Animation.json"]
    assert group(store, "New")["layers"] == [dict(layer=0, initial=None, states=[], transitions=[])]


def test_parameter_operations(store):
    g = dict(groupId="Game")
    run(store, dict(type="SetParameter", **g, parameter=dict(id="Speed", type="Number", default=2.5, name="速さ")),
        dict(type="RenameParameter", **g, parameterId="Attack", newId="Hit"),
        dict(type="SetParameter", **g, parameter=dict(id="Hit", holdFrames=None, memo="攻撃")))
    params = {p["id"]: p for p in group(store, "Game")["parameters"]}
    assert params["Speed"] == dict(id="Speed", name="速さ", type="Number", default=2.5)
    assert params["Hit"] == dict(id="Hit", memo="攻撃", type="Trigger")
    assert sum(c["parameter"] == "Hit" for t in group(store, "Game")["layers"][0]["transitions"]
               for c in t.get("conditions", [])) == 3
    refuse(store, "PARAMETER_IN_USE", dict(type="DeleteParameter", **g, parameterId="Hit"))
    refuse(store, "PARAMETER_IN_USE", dict(type="DeleteParameter", **G, parameterId="ArmUp"))
    refuse(store, "INVALID_CONDITION", dict(type="SetParameter", **g, parameter=dict(id="Hit", type="Bool")))
    refuse(store, "INVALID_PARAMETER", dict(type="SetParameter", **g, parameter=dict(id="New")))
    # 種類を替えると、合わなくなる既定値を除く
    run(store, dict(type="SetParameter", **g, parameter=dict(id="Speed", type="Bool")),
        dict(type="RenameParameter", **G, parameterId="ArmUp", newId="Raised"))
    assert "default" not in {p["id"]: p for p in group(store, "Game")["parameters"]}["Speed"]
    assert group(store)["layers"][0]["states"][1]["signals"] == [dict(marker="腕上げ", parameter="Raised")]
    run(store, dict(type="DeleteParameter", **g, parameterId="Speed"))


def test_layer_and_state_operations(store):
    run(store, dict(type="SetStateLayer", **G, layer=5, name="顔"),
        dict(type="SetState", **G, layer=5, state=dict(id="Face", animation="Walk", loop=True)),
        dict(type="SetState", **G, layer=5, state=dict(id="Second")),
        dict(type="SetStateLayer", **G, layer=5, newLayer=2, initial="Second"),
        dict(type="RenameState", **G, stateId="JumpAttack", newId="Leap"))
    data = group(store)
    assert [row["layer"] for row in data["layers"]] == [0, 1, 2]
    row = data["layers"][2]
    assert (row["name"], row["initial"]) == ("顔", "Second")
    assert [(s["x"], s["y"]) for s in row["states"]] == [(0, 0), (240, 0)]
    assert data["layers"][0]["transitions"][0]["from"] == "Leap"
    run(store, dict(type="SetState", **G, state=dict(id="Face", animation=None, x=7)))
    assert group(store)["layers"][2]["states"][0] == dict(id="Face", animation=None, x=7, y=0)
    refuse(store, "INVALID_ARGUMENT", dict(type="SetState", **G, state=dict(id="New")))
    refuse(store, "INVALID_ARGUMENT", dict(type="SetState", **G, layer=0, state=dict(id="Face")))
    refuse(store, "STATE_LAYER_NOT_FOUND", dict(type="SetState", **G, layer=9, state=dict(id="New")))
    refuse(store, "DUPLICATE_LAYER", dict(type="SetStateLayer", **G, layer=2, newLayer=0))
    refuse(store, "DUPLICATE_ID", dict(type="RenameState", **G, stateId="Leap", newId="empty"))
    refuse(store, "INVALID_BLEND", dict(type="UpdateTransition", **G, layer=1, index=0, values=dict(blend=-5)),
           dict(type="SetState", **G, state=dict(id="AirAttack", animation=None)))
    refuse(store, "CONFIRMATION_REQUIRED", dict(type="DeleteState", **G, stateId="Leap"), status=7)
    refuse(store, "CONFIRMATION_REQUIRED", dict(type="DeleteStateLayer", **G, layer=2), status=7)
    warnings = []
    apply(store, "Mini", ops(dict(type="DeleteState", **G, stateId="Idle"), dict(type="DeleteStateLayer", **G, layer=2)),
          dict(confirm=True), warnings=warnings)
    row = group(store)["layers"][0]
    assert (row["initial"], row["transitions"], len(group(store)["layers"])) == ("Leap", [], 2)
    assert any("最初のステート" in w["message"] for w in warnings)


def test_transition_operations(store):
    g = dict(groupId="Game")
    at = g | dict(layer=0)
    row = lambda: [(t["from"], t["to"]) for t in group(store, "Game")["layers"][0]["transitions"]]
    before = row()
    run(store, dict(type="AddTransition", **g, transition={"from": "*", "to": "Jump", "conditions": [dict(parameter="Jump")]}, index=1),
        dict(type="MoveTransition", **at, index=1, toIndex=0),
        dict(type="UpdateTransition", **at, index=0, values=dict(when="Marker", marker="足音", offset=-2, blend=-4)))
    assert row() == [("*", "Jump"), *before]
    assert group(store, "Game")["layers"][0]["transitions"][0] == {
        "from": "*", "to": "Jump", "when": "Marker", "marker": "足音", "offset": -2, "blend": -4,
        "conditions": [dict(parameter="Jump")]}
    run(store, dict(type="UpdateTransition", **at, index=0, values=dict(when="End", conditions=[])))
    assert group(store, "Game")["layers"][0]["transitions"][0] == {"from": "*", "to": "Jump", "when": "End", "blend": -4}
    run(store, dict(type="DeleteTransition", **at, index=0))
    assert row() == before
    for bad in (dict(type="DeleteTransition", **at, index=9), dict(type="MoveTransition", **at, index=0, toIndex=9),
                dict(type="AddTransition", **g, transition={"from": "Idle", "to": "Jump"}, index=10)):
        refuse(store, "INVALID_INDEX", bad)


def test_arrange(store):
    run(store, *(dict(type="SetState", groupId="Game", state=dict(id=k, x=0, y=0)) for k in ("Idle", "Walk", "Attack", "Jump")),
        dict(type="ArrangeStates", groupId="Game"))
    places = [(s["x"], s["y"]) for s in group(store, "Game")["layers"][0]["states"]]
    assert places == [(0, 0), (240, 0), (240, 120), (240, 240)]


def test_animation_rename_and_history(store):
    session = open_session(store, "Mini")
    session.change([dict(type="RenameAnimation", animation="Attack", newName="Slash")], None)
    assert states.users(session.doc, "Slash") == ["Event/AirAttack", "Game/Attack"]
    session.change([dict(type="SetStateGroupInfo", **G, name="別名")], None)
    assert session.dirty
    session.history()
    assert states.group_of(session.doc, "Event")["name"] == "イベント用" and states.users(session.doc, "Slash")
    session.history()
    assert not session.dirty and states.users(session.doc, "Attack")
    session.history(redo=True)
    session.history(redo=True)
    save_session(store, session)
    assert group(store)["name"] == "別名" and states.users(store.read("Mini"), "Slash")


# --- 保存

def test_storage(store):
    root = store.root
    run(store, dict(type="DuplicateSprite", destination="Copy"), dict(type="Normalize"))
    assert (root/"Copy/Animation.json").read_bytes() == (root/"Mini/Animation.json").read_bytes()
    token = generations.command(store, "Mini", "backup", {})["id"]
    old = (root/"Mini/Animation.json").read_bytes()
    run(store, dict(type="DeleteStateGroup", **G), confirm=True)
    generations.command(store, "Mini", "restore", dict(id=token, confirm=True))
    assert (root/"Mini/Animation.json").read_bytes() == old
    session = open_session(store, "Mini")
    session.change([dict(type="SetStateGroupInfo", **G, name="途中")], None)
    token = generations.autosave(store, session)
    generations.command(store, "Mini", "recover", dict(id=token, confirm=True))
    assert group(store)["name"] == "途中"
    revision = store.revision("Mini")
    run(store, dict(type="RenameSprite", newName="Unit"))
    assert not (root/"Mini").exists() and store.read("Unit").groups[0]["name"] == "途中"
    raw = (root/"Unit/Animation.json").read_bytes()
    assert raw.endswith(b"}\n") and b"\r" not in raw and b"\n\t" in raw
    (root/"Unit/Animation.json").write_bytes(raw.replace("途中".encode(), b"Edited"))
    assert store.revision("Unit") != revision


@pytest.mark.parametrize("fmt", ["elements", "atlas"])
def test_export(store, tmp_path, fmt):
    """出力に、そのまま含める。外したアニメーションを使うステートは警告する。"""
    dest = tmp_path/"Out/Mini"
    raw = (store.root/"Mini/Animation.json").read_bytes()
    warnings = []
    report = export(store, "Mini", dict(output=str(dest), format=fmt, verify=True), warnings, [])
    assert (dest/"Animation.json").read_bytes() == raw and str(dest/"Animation.json") in report["createdFiles"]
    assert "STATE_ANIMATION_MISSING" not in {w["code"] for w in warnings}
    report = export(store, "Mini", dict(output=str(dest), format=fmt, animations="Idle,Jump", confirm=True), warnings, [])
    missing = [w["message"] for w in warnings if w["code"] == "STATE_ANIMATION_MISSING"]
    assert any("Attack" in text for text in missing) and not any("Jump が" in text for text in missing)
    assert str(dest/"Animation.json") in report["unchangedFiles"]
    # グループを消すと、出力からも消す
    run(store, *(dict(type="DeleteStateGroup", groupId=g["id"]) for g in store.read("Mini").groups), confirm=True)
    report = export(store, "Mini", dict(output=str(dest), format=fmt, confirm=True), [], [])
    assert str(dest/"Animation.json") in report["removedFiles"] and not (dest/"Animation.json").exists()


def test_rebuild_without_states(store, tmp_path):
    """以前の版で出力したものには Animation.json がないため、なくても管理記録を作り直せる。"""
    dest = tmp_path/"Out/Mini"
    export(store, "Mini", dict(output=str(dest), format="elements"), [], [])
    (dest/"Animation.json").unlink()
    next((store.root/".SpriteMaster/Exports").glob("*.json")).unlink()
    report = export(store, "Mini", {"output": str(dest), "format": "elements", "rebuild-manifest": True, "confirm": True}, [], [])
    assert report["missingFiles"] == ["Animation.json"]
    # 続けて出力すると、加わる
    export(store, "Mini", dict(output=str(dest), format="elements", confirm=True), [], [])
    assert (dest/"Animation.json").exists()


def test_import_atlas(store, tmp_path):
    dest = tmp_path/"Out/Mini"
    export(store, "Mini", dict(output=str(dest), format="atlas"), [], [])
    import_atlas(store, "Back", dict(atlas=str(dest/"Mini.json")), [])
    assert (store.root/"Back/Animation.json").read_bytes() == (store.root/"Mini/Animation.json").read_bytes()
    assert store.read("Back").groups == store.read("Mini").groups


def test_not_settled_before_coming_transition(store):
    """時機を待っている遷移があれば、落ち着いたことにしない。"""
    run(store, dict(type="CreateStateGroup", group=dict(
        id="Stop", parameters=[dict(id="Walking", type="Bool", default=True)],
        layers=[dict(layer=0, initial="Walk", states=[dict(id="Walk", animation="Walk", loop=True), dict(id="Idle", animation="Idle", loop=True)],
                     transitions=[go("Walk", "Idle", on("Walking", False), when="Marker", marker="足音"),
                                  go("Idle", "Walk", on("Walking"), when="Marker", marker="ない")])])))
    machine = Machine(store.read("Mini"), "Stop")
    assert machine.settled == 0
    machine.update(5)
    machine.set("Walking", False)
    machine.update(1)
    assert machine.settled is None
    machine.update(10)
    assert machine.settled == 9 and machine.layers[0].state["id"] == "Idle"
    # イベントが見つからない遷移は、来ることがない
    machine.set("Walking", True)
    machine.update(1)
    assert machine.settled is not None


def test_reserved_name(store):
    for name in ("Animation", "animation", "Sub/ANIMATION"):
        with pytest.raises(Problem) as exc:
            apply(store, name, ops(dict(type="CreateSprite")), {})
        assert exc.value.code == "INVALID_NAME"
    refuse(store, "INVALID_NAME", dict(type="RenameSprite", newName="Animation"))
    # 以前に作られた同名の対象は、そのまま開ける。ステート群だけを作れない
    shutil.copytree(store.root/"Pair", store.root/"Animation")
    (store.root/"Animation/Pair.json").rename(store.root/"Animation/Animation.json")
    assert store.read("Animation").groups == [] and "Animation/Animation.json" in inventory(store.root, "Animation")
    refuse(store, "INVALID_NAME", dict(type="CreateStateGroup", group=dict(id="A")), target="Animation")


def test_particle(store):
    apply(store, "Fire", ops(dict(type="CreateSprite", kind="Particle")), {})
    refuse(store, "UNSUPPORTED_TARGET", dict(type="CreateStateGroup", group=dict(id="A")), target="Fire")


# --- コマンド

def test_states_run(store, capsys, monkeypatch):
    result = answer(store, capsys, monkeypatch, "states-run", "Mini", "--group", "Event", "--state", "JumpAttack", "--to", 60)
    data = result["data"]
    assert brief(data["log"]) == TIMELINE and (data["settled"], data["settledFrame"]) == (True, 53)
    assert data["log"][0] == dict(frame=12, type="Event", layer=0, state="JumpAttack", name="腕上げ", value="", signals=["ArmUp"])
    assert data["layers"] == [dict(layer=0, state="Idle", animation="Idle", frame=27, blending=False),
                              dict(layer=1, state="Empty", animation=None, frame=0, blending=False)]
    data = answer(store, capsys, monkeypatch, "states-run", "Mini", "--group", "Game", "--to", 90,
                  "--set", "20:Walking=false,0:Walking=true,30:Attack")["data"]
    assert [(e["frame"], e["to"]) for e in data["log"] if e["type"] == "Transition"] == [
        (0, "Walk"), (20, "Idle"), (30, "Attack"), (60, "Idle")]
    assert data["parameters"] == dict(Walking=False, Grounded=True, Attack=False, Jump=False)
    for args, code in [((), 2), (("--group", "Game"), 2), (("--group", "No", "--to", 1), 3),
                       (("--group", "Game", "--to", 1, "--set", "5:Attack"), 2),
                       (("--group", "Game", "--to", 1, "--set", "0:Attack=3"), 3),
                       (("--group", "Game", "--to", 1, "--set", "0:No"), 3),
                       (("--group", "Game", "--to", 1, "--state", "No"), 3),
                       (("--group", "Game", "--to", 99999), 2)]:
        assert answer(store, capsys, monkeypatch, "states-run", "Mini", *args)["exitCode"] == code, args


def test_read_commands(store, capsys, monkeypatch):
    assert answer(store, capsys, monkeypatch, "get", "Mini", "--group", "Event")["data"]["stateGroup"] == group(store)
    assert answer(store, capsys, monkeypatch, "get", "Mini", "--group", "Event", "--element", "Dot")["exitCode"] == 2
    for extra in ((), ("--full",)):
        data = answer(store, capsys, monkeypatch, "info", "Mini", *extra)["data"]
        assert data["stateGroups"] == [dict(id="Event", stateCount=4, displayName="イベント用"), dict(id="Game", stateCount=4)]
    assert "stateGroups" not in answer(store, capsys, monkeypatch, "info", "Tree")["data"]
