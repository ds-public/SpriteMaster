"""挙動の 12 操作と、パーティクルに対応したコマンド。"""

import json
import sys

import numpy as np
import pytest
from PIL import Image

from sprite_master.adapters.workspace import checked
from sprite_master.application.editing import apply
from sprite_master.bootstrap import main
from sprite_master.core.behaviors import COMPOSITE_ONLY, OPS
from sprite_master.core.model import Problem
from test_p1 import cli
from test_p2 import ops
from test_p8_files import contents, fire

B = dict(behaviorId="Burn")
E = B | dict(emitterId="Core")


def run(store, *operations, **options):
    return apply(store, "Fire", ops(*operations), options)


def behavior(store, key="Burn"):
    return next(b for b in store.read("Fire").definition["behaviors"] if b["id"] == key)


def refuse(store, code, *operations, target="Fire", **options):
    before = contents(store.root, target)
    with pytest.raises(Problem) as exc:
        apply(store, target, ops(*operations), {"confirm": True} | options)
    assert exc.value.code == code, exc.value
    assert contents(store.root, target) == before
    return exc.value


def status(root, capsys, monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["spritemaster.py", *map(str, args), "--root", str(root), "--json"])
    code = main()
    answer = checked(capsys.readouterr().out.encode(), "CommandResult")
    assert answer["exitCode"] == code
    return code, answer


def test_defaults(fire):
    result = run(fire, dict(type="AddBehavior", behavior=dict(id="New")),
                 dict(type="AddEmitter", behaviorId="New", emitter=dict(id="One", elementId="Dot")))
    assert result["affectedBehaviors"] == ["New"]
    data = behavior(fire, "New")
    emitter, = data.pop("emitters")
    assert data == dict(id="New", duration=1, loop=False, warmupTime=0, simulationSpace="Local",
                        random=dict(mode="Time", seed=0))
    same = lambda v: dict(min=v, max=v)
    assert emitter == dict(
        id="One", elementId="Dot", blendMode="Alpha", emission=dict(startTime=0, endTime=None, rate=10, bursts=[]),
        offset=dict(x=0, y=0), shape=dict(type="Point"),
        initial=dict(lifetime=same(1), directionMode="Fixed", direction=90, spread=0, speed=same(50), rotation=same(0),
                     angularVelocity=same(0), scale=same(1), color=same("#FFFFFFFF")),
        forces=dict(gravity=dict(x=0, y=0), drag=same(0), radialAcceleration=same(0), tangentialAcceleration=same(0)),
        orientation="Free", scaleOverLife=[], colorOverLife=[], animation=None)


def test_partial_update(fire):
    old = behavior(fire)["emitters"][0]
    run(fire, dict(type="SetEmitter", **E, values=dict(initial=dict(speed=dict(max=80.123456)))))
    new = behavior(fire)["emitters"][0]
    assert new["initial"]["speed"] == dict(min=50, max=80.1235)
    new["initial"]["speed"]["max"] = 50
    assert new == old
    run(fire, dict(type="SetEmitter", **E, values=dict(
        shape=dict(type="Circle", radius=10), animation=dict(name="Fade", mode="Loop"),
        scaleOverLife=[dict(time=0, value=1), dict(time=1, value=0)])),
        dict(type="SetBehavior", **B, values=dict(random=dict(mode="Fixed"), duration=2)))
    data = behavior(fire)
    assert data["random"] == dict(mode="Fixed", seed=0) and data["duration"] == 2
    assert data["emitters"][0]["shape"] == dict(type="Circle", radius=10, innerRadius=0)
    assert data["emitters"][0]["animation"] == dict(name="Fade", mode="Loop", speed=1, randomStart=False)
    # 形状と寿命変化は、以前の内容を残さず置き換える。
    run(fire, dict(type="SetEmitter", **E, values=dict(shape=dict(type="Rectangle", width=4, height=2),
                                                      scaleOverLife=[], animation=None)))
    data = behavior(fire)["emitters"][0]
    assert data["shape"] == dict(type="Rectangle", width=4, height=2)
    assert data["scaleOverLife"] == [] and data["animation"] is None


def test_order_copy_remove(fire):
    run(fire, dict(type="DuplicateBehavior", behaviorId="Pop", newId="Third"),
        dict(type="ReorderBehavior", behaviorId="Third", index=0),
        dict(type="DuplicateEmitter", **E, newId="Copy"),
        dict(type="DuplicateEmitter", **E, newId="Core", targetBehaviorId="Third"),
        dict(type="ReorderEmitter", behaviorId="Burn", emitterId="Copy", index=0))
    doc = fire.read("Fire").definition["behaviors"]
    assert [b["id"] for b in doc] == ["Third", "Burn", "Pop"]
    assert [e["id"] for e in doc[0]["emitters"]] == ["Spark", "Core"]
    assert [e["id"] for e in doc[1]["emitters"]] == ["Copy", "Core"]
    refuse(fire, "CONFIRMATION_REQUIRED", dict(type="RemoveBehavior", behaviorId="Third"), confirm=False)
    run(fire, dict(type="RemoveBehavior", behaviorId="Third"),
        dict(type="RemoveEmitter", behaviorId="Burn", emitterId="Copy"), confirm=True)
    assert [e["id"] for e in behavior(fire)["emitters"]] == ["Core"]


@pytest.mark.parametrize("code,op", [
    ("DUPLICATE_ID", dict(type="AddBehavior", behavior=dict(id="burn"))),
    ("DUPLICATE_ID", dict(type="RenameBehavior", behaviorId="Pop", newId="Burn")),
    ("DUPLICATE_ID", dict(type="DuplicateBehavior", behaviorId="Pop", newId="BURN")),
    ("DUPLICATE_ID", dict(type="AddEmitter", behaviorId="Burn", emitter=dict(id="core", elementId="Dot"))),
    ("DUPLICATE_ID", dict(type="DuplicateEmitter", behaviorId="Burn", emitterId="Core", newId="Core")),
    ("BEHAVIOR_NOT_FOUND", dict(type="SetBehavior", behaviorId="No", values=dict(duration=1))),
    ("BEHAVIOR_NOT_FOUND", dict(type="RemoveBehavior", behaviorId="No")),
    ("EMITTER_NOT_FOUND", dict(type="SetEmitter", behaviorId="Burn", emitterId="No", values=dict(blendMode="Alpha"))),
    ("EMITTER_NOT_FOUND", dict(type="RemoveEmitter", behaviorId="Burn", emitterId="No")),
    ("EMITTER_NOT_FOUND", dict(type="RenameEmitter", behaviorId="Burn", emitterId="No", newId="A")),
    ("INVALID_INDEX", dict(type="ReorderBehavior", behaviorId="Burn", index=2)),
    ("INVALID_INDEX", dict(type="ReorderEmitter", behaviorId="Burn", emitterId="Core", index=1)),
    ("ELEMENT_NOT_FOUND", dict(type="AddEmitter", behaviorId="Burn", emitter=dict(id="A", elementId="No"))),
    ("INVALID_SCHEMA", dict(type="SetEmitter", behaviorId="Burn", emitterId="Core", values=dict(id="A"))),
    ("INVALID_SCHEMA", dict(type="SetBehavior", behaviorId="Burn", values=dict(emitters=[]))),
    ("INVALID_SCHEMA", dict(type="SetEmitter", behaviorId="Burn", emitterId="Core", values=dict(initial={}))),
])
def test_refused(fire, code, op):
    # 先に成功した操作も残さない。
    refuse(fire, code, dict(type="RenameBehavior", behaviorId="Pop", newId="Bang") if op.get("behaviorId") != "Pop"
           else dict(type="SetBehavior", behaviorId="Pop", values=dict(duration=3)), op)


def test_error_points_at_cause(fire):
    exc = refuse(fire, "INVALID_SCHEMA", dict(type="SetEmitter", **E, values=dict(initial=dict(speed=dict(min="a")))))
    assert "operations[0].values.initial.speed.min" in str(exc)


def test_interim_state_is_allowed(fire):
    """操作列の途中だけの不整合は許し、最後の状態で判定する。"""
    run(fire, dict(type="SetEmitter", **E, values=dict(initial=dict(speed=dict(min=90)))),
        dict(type="SetEmitter", **E, values=dict(initial=dict(speed=dict(max=95)))))
    assert behavior(fire)["emitters"][0]["initial"]["speed"] == dict(min=90, max=95)


def test_references(fire):
    assert "Burn/Core" in str(refuse(fire, "ELEMENT_IN_USE", dict(type="RemoveElement", elementId="Dot")))
    assert "Burn/Core" in str(refuse(fire, "ANIMATION_IN_USE", dict(type="DeleteAnimation", animation="Fade")))
    with pytest.raises(Problem):
        run(fire, dict(type="DeleteImage", image="Dot"), confirm=True)
    run(fire, dict(type="RenameElement", elementId="Dot", newId="Spot"),
        dict(type="RenameAnimation", animation="Fade", newName="Out"),
        dict(type="RenameImage", image="Dot", newName="Pixel"))
    doc = fire.read("Fire")
    emitter = doc.definition["behaviors"][0]["emitters"][0]
    assert emitter["elementId"] == "Spot" and emitter["animation"]["name"] == "Out"
    assert doc.animations["Out"]["tracks"][0]["elementId"] == "Spot" and doc.elements[0]["image"] == "Pixel"
    run(fire, dict(type="SetEmitter", **E, values=dict(animation=None)),
        dict(type="DeleteAnimation", animation="Out"), confirm=True)


def test_wrong_kind(fire):
    sample = dict(ReparentElement=dict(elementId="Dot", parentId=None), SetGroupOpacity=dict(enabled=True),
                  SetBlendMode=dict(blendMode="Additive"), AddEvent=dict(animation="Fade", event=dict(frame=1, name="A", value="")),
                  ClearEvents=dict(animation="Fade"))
    assert sample.keys() <= set(COMPOSITE_ONLY)
    for kind, args in sample.items():
        refuse(fire, "UNSUPPORTED_TARGET", dict(type=kind, **args))
    for values in (dict(position=dict(x=1, y=0)), dict(visible=False), dict(priority=1)):
        refuse(fire, "UNSUPPORTED_TARGET", dict(type="SetElement", elementId="Dot", values=values))
    refuse(fire, "UNSUPPORTED_TARGET", dict(type="AddElement", element=dict(id="A", image="Dot", parentId="Dot")))
    refuse(fire, "IMAGE_NOT_FOUND", dict(type="AddElement", element=dict(id="A")))
    refuse(fire, "IMAGE_NOT_FOUND", dict(type="SetElementImage", elementId="Dot", image=None))
    for op in (dict(type="AddBehavior", behavior=dict(id="A")), dict(type="RemoveEmitter", **E)):
        assert op["type"] in OPS
        refuse(fire, "UNSUPPORTED_TARGET", op, target="Mini")


def test_part_edit(fire):
    run(fire, dict(type="SetElement", elementId="Dot", values=dict(scale=2, color="#ffff0000", pivot=dict(x=0, y=0))),
        dict(type="DuplicateElement", elementId="Dot", newId="Two"),
        dict(type="ReorderElement", elementId="Two", index=0),
        dict(type="SetKey", animation="Fade", elementId="Dot", property="position", key=dict(frame=10, x=4, y=0)))
    doc = fire.read("Fire")
    assert list(doc.nodes) == ["Two", "Dot"] and doc.nodes["Dot"]["color"] == "#FFFF0000"
    assert doc.nodes["Two"].keys() == doc.nodes["Dot"].keys() and "parentId" not in doc.nodes["Two"]


def test_warnings(fire, capsys, monkeypatch):
    root = fire.root
    run(fire, dict(type="CreateImage", image="Spare", width=8, height=8))
    edit = root / "Edit.json"
    edit.write_bytes(ops(dict(type="RenameEmitter", **E, newId="Fire")))
    code, answer = status(root, capsys, monkeypatch, "apply", "Fire", "--input", edit)
    assert code == 0 and ["EDIT_WARNING"] == [w["code"] for w in answer["warnings"]]
    # 未使用の素材は制作途中では普通なので、検証コマンドだけで知らせる。
    assert not status(root, capsys, monkeypatch, "info", "Fire")[1]["warnings"]
    assert "UNUSED_IMAGE" in [w["code"] for w in status(root, capsys, monkeypatch, "validate", "Fire")[1]["warnings"]]


def test_read_commands(fire):
    root = fire.root
    info = cli(root, "info", "Fire", "--full")
    assert info["type"] == "Particle" and info["particle"] == fire.read("Fire").definition
    assert [(b["id"], b["emitterCount"], b["particleEstimate"]) for b in info["behaviors"]] == [("Burn", 1, 10), ("Pop", 1, 5)]
    assert cli(root, "info", "Mini")["type"] == "CompositeSprite"
    assert cli(root, "get", "Fire", "--behavior", "Pop")["behavior"]["id"] == "Pop"
    assert cli(root, "get", "Fire", "--behavior", "Burn", "--emitter", "Core")["emitter"]["elementId"] == "Dot"
    assert cli(root, "get", "Fire", "--element", "Dot")["element"]["image"] == "Dot"
    assert cli(root, "get", "Fire", "--animation", "Fade")["animation"]["durationFrames"] == 10
    assert cli(root, "tree", "Fire")["roots"][0]["elementId"] == "Dot"
    assert cli(root, "unused", "Fire")["images"] == []
    assert cli(root, "colors", "Fire")["colors"]


def test_simulate(fire):
    root = fire.root
    data = cli(root, "simulate", "Fire", "--behavior", "Pop", "--time", "0.5")
    assert data["seed"] == 7 and data["count"] == 5 and data["finishTime"] == 1 and not data["loop"]
    assert [p["index"] for p in data["particles"]] == list(range(5))
    for p in data["particles"]:
        assert p["position"] == pytest.approx(dict(x=0, y=25)) and p["velocity"] == pytest.approx(dict(x=0, y=50))
        assert p["color"] == "#FFFFFFFF" and p["age"] == .5 and p["animationFrame"] is None
    again = [cli(root, "simulate", "Fire", "--time", "3", "--seed", "11") for _ in range(2)]
    assert again[0] == again[1] and again[0]["loop"] and again[0]["finishTime"] is None
    assert again[0] != cli(root, "simulate", "Fire", "--time", "3", "--seed", "12")
    assert cli(root, "simulate", "Fire", "--time", "3", "--loop", "off")["count"] == 0
    # 時間方式で得た値を指定すると、同じ結果になる。
    first = cli(root, "simulate", "Fire", "--time", "0.7")
    assert first == cli(root, "simulate", "Fire", "--time", "0.7", "--seed", str(first["seed"]))


def pixels(path):
    with Image.open(path) as image:
        return np.array(image)


def test_render(fire, tmp_path):
    root = fire.root
    view = ["--behavior", "Pop", "--time", "0.5", "--screen", "64x64"]
    a = cli(root, "render", "Fire", "--output", str(tmp_path/"A.png"), *view)
    assert (a["seed"], a["particleCount"], a["behavior"]) == (7, 5, "Pop")
    cli(root, "render", "Fire", "--output", str(tmp_path/"B.png"), *view)
    one = pixels(tmp_path/"A.png")
    assert np.array_equal(one, pixels(tmp_path/"B.png"))
    # 中央から上へ 25 移動した 4x4 の点。
    rows, cols = np.nonzero(one[..., 3])
    assert (rows.min(), rows.max(), cols.min(), cols.max()) == (5, 8, 30, 33)
    assert cli(root, "bounds", "Fire", "--mode", "visible", *view)["bounds"] == dict(x=30, y=55, width=4, height=4)
    moved = cli(root, "bounds", "Fire", "--mode", "visible", *view, "--origin", "10,0")["bounds"]
    assert moved == dict(x=8, y=23, width=4, height=4)
    sheet = cli(root, "render", "Fire", "--sheet", "--output", str(tmp_path/"S.png"), "--behavior", "Pop",
                "--screen", "64x64", "--from", "0", "--to", "1", "--step", "30", "--columns", "2")
    assert (sheet["width"], sheet["height"], sheet["seed"]) == (128, 64, 7)
    assert np.array_equal(pixels(tmp_path/"S.png")[:, 64:], one)
    cli(root, "render", "Fire", "--output", str(tmp_path/"P.png"), "--animation", "Fade", "--frame", "0",
        "--screen", "16x16")
    part = pixels(tmp_path/"P.png")
    assert np.count_nonzero(part[..., 3]) == 16 and part[6:10, 6:10, 3].all()


def test_additive_background(fire, tmp_path):
    root = fire.root
    run(fire, dict(type="SetEmitter", behaviorId="Pop", emitterId="Spark", values=dict(blendMode="Additive")),
        dict(type="SetElement", elementId="Dot", values=dict(color="#80FF0000")))
    view = ["--behavior", "Pop", "--time", "0", "--screen", "16x16"]
    cli(root, "render", "Fire", "--output", str(tmp_path/"A.png"), *view)
    cli(root, "render", "Fire", "--output", str(tmp_path/"B.png"), *view, "--background", "transparent")
    # 5 個の加算は赤の上限に達し、透明背景では通常合成のアルファになる。
    assert pixels(tmp_path/"A.png")[8, 8].tolist() == [255, 0, 0, 255]
    assert pixels(tmp_path/"B.png")[8, 8].tolist() == [255, 0, 0, round(255*(1-(1-128/255)**5))]


def test_apply_preview(fire, tmp_path):
    root = fire.root
    paths = {k: str(tmp_path/f"{k}.png") for k in ("before", "preview", "diff")}
    change = dict(type="SetEmitter", behaviorId="Burn", emitterId="Core", values=dict(offset=dict(x=20)))
    result = run(fire, change, **paths, **{"time": "0.4", "screen": "96x96", "dry-run": True})
    assert not result["committed"] and result["seed"] >= 0
    a, b = pixels(paths["before"]), pixels(paths["preview"])
    # 同じ乱数の値で描くため、移動した分だけがずれる。
    assert a.any() and np.array_equal(a[:, :-20], b[:, 20:])
    new = run(fire, dict(type="AddBehavior", behavior=dict(id="New", emitters=[dict(id="A", elementId="Dot")])),
              **{k: str(tmp_path/f"{k}2.png") for k in ("before", "preview")}, behavior="New", time="0.5")
    assert new["affectedBehaviors"] == ["New"]
    assert not pixels(tmp_path/"before2.png").any() and pixels(tmp_path/"preview2.png").any()


@pytest.mark.parametrize("code,args", [
    (3, ["order", "Fire"]), (3, ["hit", "Fire", "--point", "0,0"]),
    (3, ["pose", "Fire", "--animation", "Fade", "--frame", "0"]),
    (3, ["events", "Fire", "--animation", "Fade", "--from", "0", "--to", "1"]),
    (3, ["simulate", "Mini"]), (3, ["bounds", "Mini", "--time", "0"]), (3, ["bounds", "Mini", "--behavior", "A"]),
    (3, ["get", "Mini", "--behavior", "A"]), (3, ["simulate", "Fire", "--behavior", "No"]),
    (3, ["simulate", "Fire", "--emitter", "No"]),
    (2, ["bounds", "Fire", "--behavior", "Burn", "--animation", "Fade"]), (2, ["bounds", "Fire", "--frame", "1"]),
    (2, ["simulate", "Fire", "--time", "-1"]), (2, ["simulate", "Fire", "--time", "nan"]),
    (2, ["simulate", "Fire", "--seed", "-1"]), (2, ["simulate", "Fire", "--seed", "2147483648"]),
    (2, ["simulate", "Fire", "--loop", "maybe"]), (2, ["bounds", "Fire", "--origin", "1"]),
    (2, ["create", "New", "--type", "sprite"]), (2, ["list", "--type", "sprite"]),
    (2, ["get", "Fire", "--emitter", "Core"]), (2, ["render", "Fire", "--output", "A.png", "--from", "0"]),
    (2, ["render", "Fire", "--sheet", "--output", "A.png", "--from", "2", "--to", "1"]),
    (2, ["render", "Fire", "--sheet", "--output", "A.png", "--step", "0"]),
])
def test_command_refused(fire, capsys, monkeypatch, code, args):
    monkeypatch.chdir(fire.root)
    before = contents(fire.root, ".")
    got, answer = status(fire.root, capsys, monkeypatch, *args)
    assert got == code, answer
    if code == 3 and args[0] in ("order", "hit", "pose", "events"):
        assert answer["errors"][0]["code"] == "UNSUPPORTED_TARGET"
    assert contents(fire.root, ".") == before


def test_loop_option(fire, capsys, monkeypatch):
    """--loop は on・off の省略時に、次の指定を値として読まない。"""
    for args, expected in (([], False), (["--loop"], True), (["--loop", "on"], True), (["--loop", "off"], False)):
        for tail in ([], ["--time", "0.1"]):
            answer = status(fire.root, capsys, monkeypatch, "simulate", "Fire", "--behavior", "Pop", *args, *tail)[1]
            assert answer["data"]["loop"] is expected and answer["data"]["time"] == (.1 if tail else 0)
    assert json.dumps(answer)
