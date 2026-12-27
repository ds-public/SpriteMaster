"""Motion の独立検算と編集・再読込の確認。"""

from pathlib import Path
import json
import math
import re

import pytest

from sprite_master.adapters.storage import Storage
from sprite_master.adapters.workspace import inventory
from sprite_master.application.editing import apply, open_session, save_session
from sprite_master.core.model import Problem
from sprite_master.core.motion import arc, duration, ease, evaluate, events, sample, track
from sprite_master.core.time_edit import TIME_OPS
from test_p1 import cli
from test_p2 import ops, work

DOCS = Path(__file__).parents[2]/"documents"
CASES = re.findall(r"^\| ((?:In|Out)\w+|Linear|Step) \| ([0-9. |\-]+)\|$", (DOCS/"06-Easing.md").read_text("utf8"), re.M)
STROKE = dict(type="Stroke", image="Dot", points=[dict(x=0, y=0)], size=7, color="#80FF0000")


def op(kind, **fields):
    return dict({"type": kind, "animation": "Motion"}, **fields)


def key(kind, frame, x, node="Dot"):
    return op(kind, elementId=node, property="position", key=dict(frame=frame, x=x, y=0))


@pytest.fixture
def motion(work):
    store = Storage(work)
    items = [dict(type="AddElement", element=dict(id="Bone")), op("CreateAnimation", durationFrames=60)]
    for f in (20, 40):
        items.extend([key("AddKey", f, 0), key("AddKey", f, 0, "Bone"),
                      op("AddEvent", event=dict(frame=f, name="足音", value=str(f)))])
    apply(store, "Mini", ops(*items), {})
    return store


@pytest.mark.parametrize("name,weights", CASES)
def test_easing(name, weights):
    assert len(CASES) == 32
    expected = [float(n) for n in weights.split("|")]
    for t, w in zip((.125, .25, .5, .75, .875), expected, strict=True):
        assert abs(ease(name, t)-w) <= .000001
    assert ease(name, 0) == 0 and ease(name, 1) == 1
    if name == "Step":
        assert ease(name, math.nextafter(1., 0.)) == 0


def test_arcs():
    for angle in (0, 360, 720):
        for d in (0, 1, -1):
            keys = [dict(frame=60, value=angle, direction=d)]
            assert sample("rotation", keys, 0, 30) == angle*(d or 1)/2
            assert sample("rotation", keys, 0, 60) == angle
    assert arc(270, 0) == -90 and arc(-180, 0) == -180 and arc(450, -1) == -630
    assert sample("size", [dict(frame=10, width=8, height=8)], dict(width=0, height=0), 9.99)["width"] == 0
    assert sample("scale", [dict(frame=10, value=1, ease="InBack")], 0, 2) == 0


def test_events():
    anim = dict(tracks=[], events=[dict(frame=f, name=n, value=str(i))
                                  for i, (f, n) in enumerate([(0, "Start"), (30, "A"), (30, "A"), (60, "End")])])
    assert duration(anim) == 60
    assert [e["value"] for e in events(anim, 29, 61, True)] == ["1", "2", "3", "0"]
    assert [e["value"] for e in events(anim, 0, 120, True)] == ["1", "2", "3", "0"]*2
    assert not events(dict(tracks=[], events=anim["events"][:1]), 0, 60, True)
    assert not events(anim, 30, 30)


def test_orphan(motion):
    remove = dict(type="RemoveElement", elementId="Bone")
    apply(motion, "Mini", ops(remove, op("ClearEvents"), op("SetDuration", durationFrames=None)), {"confirm": True})
    doc = motion.read("Mini")
    a = doc.animations["Motion"]
    assert "Bone" not in doc.nodes and track(a, "Bone") and duration(a) == 40
    move = op("SetTrackTarget", elementId="Bone", targetElementId="Dot")
    assert apply(motion, "Mini", ops(move), {"dry-run": True})["requiresConfirmation"]
    apply(motion, "Mini", ops(move), {"confirm": True})
    assert len(motion.read("Mini").animations["Motion"]["tracks"]) == 1


@pytest.mark.parametrize("scope", ["All", "Elements"])
def test_delete(motion, scope):
    tab = open_session(motion, "Mini")
    cmd = op("DeleteFrames", frame=15, count=10, scope=scope)
    if scope == "Elements":
        cmd.update(elementIds=["Dot"])
    tab.change([cmd], None)
    a = tab.doc.animations["Motion"]
    assert duration(a) == (50 if scope == "All" else 60)
    assert [k["frame"] for k in track(a, "Dot")["position"]] == [30]
    expected = [30] if scope == "All" else [20, 40]
    assert [e["frame"] for e in a["events"]] == expected
    assert [k["frame"] for k in track(a, "Bone")["position"]] == expected
    tab.history()
    assert not tab.dirty
    with pytest.raises(Problem):
        tab.change([dict(type="LockElement", elementId="Dot"), cmd], None)
    assert not tab.dirty
    tab.change([op("DeleteFrames", frame=0, count=61, scope="All")], None)
    assert duration(tab.doc.animations["Motion"]) == 0
    with pytest.raises(Problem):
        tab.change([cmd], None)


def test_auto(motion):
    tab = open_session(motion, "Mini")
    tab.animation = "Motion"
    tab.change([op("AddKey", elementId="Dot", property="rotation", key=dict(frame=30, value=360))], None)
    for enabled in (False, True):
        tab.auto_key = enabled
        tab.frame = 29.5
        tab.stage_pose("Dot", dict(position=dict(x=2, y=0)))
        tab.commit()
        assert tab.frame == 30
        assert tab.pose().nodes["Dot"]["position"]["x"] == (2 if enabled else 0)
        assert tab.pose().nodes["Dot"]["rotation"] == 360
        assert tab.doc.nodes["Dot"]["position"]["x"] == 0


def test_extend_drag(motion):
    tab = open_session(motion, "Mini")
    tab.animation = "Motion"
    tab.frame = 61
    tab.stage_pose("Dot", dict(position=dict(x=1, y=0)))
    with pytest.raises(Problem, match="確認"):
        tab.commit()
    tab.cancel()
    assert not tab.dirty
    assert duration(tab.doc.animations["Motion"]) == 60


def test_c02(motion):
    before = inventory(motion.root, "Mini")
    raw = ops(dict(type="CreateImage", image="New", width=8, height=8),
              key("AddKey", 15, 2), key("AddKey", 15, 3))
    with pytest.raises(Problem) as exc:
        apply(motion, "Mini", raw, {})
    assert (exc.value.code, exc.value.status, exc.value.index) == ("KEY_ALREADY_EXISTS", 3, 2)
    result = cli(motion.root, "apply", "Mini", "--input", "-", raw=raw, status=3)
    assert not result["committed"] and result["failedOperationIndex"] == 2
    assert inventory(motion.root, "Mini") == before


def test_cli(motion):
    ask = lambda name, *args, **kw: cli(motion.root, name, "Mini", *args, **kw)
    args = "--animation", "Motion"
    assert ask("unused")["images"] == []
    assert ask("pose", *args, "--frame", "0.5")["elements"][0]["elementId"] == "Dot"
    assert [e["value"] for e in ask("events", *args, "--from", "20", "--to", "80", "--loop")["events"]] == ["40", "20"]
    assert ask("get", *args, "--element", "Dot", "--property", "position")["track"]["position"][0]["frame"] == 20
    ask("events", *args, "--from", "10", "--to", "9", status=2)
    ask("pose", *args, "--frame", "-1", status=2)
    cli(motion.root, "unused", "Bad", status=3)


def test_all_ops(motion):
    row = dict(elementId="Dot", property="position")
    event = dict(frame=10, name="E", value="")
    batch = [
        op("CreateAnimation", animation="Test"), op("DeleteAnimation", animation="Test"),
        op("DuplicateAnimation", newName="Other"), op("RenameAnimation", animation="Other", newName="Tmp"),
        op("SetAnimationDescription", animation="Tmp", name="仮", memo="試し"),
        op("ClearAnimation", animation="Tmp"), op("SetDuration", durationFrames=61),
        op("RemoveTrack", elementId="Bone"),
        op("SetTrackTarget", elementId="Dot", targetElementId="Bone"),
        key("AddKey", 10, 2), key("SetKey", 10, 3), key("UpdateKey", 10, 4),
        op("SetKeys", **row, keys=[dict(frame=12, x=3, y=0), dict(frame=16, x=3, y=0)]),
        op("RemoveKey", **row, frame=12), op("SetEase", **row, frame=10, ease="InQuad"),
        op("MoveKey", **row, frame=10, toFrame=9),
        op("CopyKeys", **row, **{"from": 0, "to": 20}, buffer="buf"),
        op("PasteKeys", elementId="Dot", buffer="buf", frame=30),
        op("ShiftKeys", **row, **{"from": 30, "to": 37}, offsetFrames=1),
        op("MirrorKeys", sourceElementId="Dot", targetElementId="Bone", mirrorX=True,
           wrap=True, halfCycle=True, generateEndKey=True),
        op("InsertFrames", scope="All", frame=1, count=2), op("DeleteFrames", scope="All", frame=1, count=2),
        op("AddEvent", event=event), op("UpdateEvent", frame=10, index=0, values=dict(value="10")),
        op("CopyEvents", **{"from": 10, "to": 20}, toFrame=20),
        op("ReorderEvent", frame=20, index=0, toIndex=1), op("MoveEvent", frame=30, index=0, toFrame=40),
        op("RemoveEvent", frame=40, index=0), op("ClearEvents", animation="Tmp")]
    assert {x["type"] for x in batch} == set(TIME_OPS)
    args = "apply", "Mini", "--input", "-"
    raw = ops(*batch)
    plan = cli(motion.root, *args, "--dry-run", raw=raw)
    assert plan["requiresConfirmation"]
    cli(motion.root, *args, "--confirm", "--expect-revision", plan["revision"],
        "--expect-operation-hash", plan["operationHash"], raw=raw)
    anim = motion.read("Mini").animations["Motion"]
    assert [e["value"] for e in anim["events"]] == ["10", "10", "20", "20"]
    keys = track(anim, "Bone")["position"]
    assert next(k for k in keys if k["frame"] == 39)["x"] == -4
    assert keys[-1]["frame"] == 61
    for cmd in batch:
        with pytest.raises(Problem, match="Operations"):
            apply(motion, "Mini", ops(dict(cmd, invalid=True)), {})


def test_image_refs(motion):
    tab = open_session(motion, "Mini")
    tab.change([dict(type="DuplicateImage", image="Dot", newName="Alt"),
                op("SetKey", elementId="Dot", property="image", key=dict(frame=10, value="Alt")),
                dict(type="RenameImage", image="Alt", newName="Next"),
                dict(type="DuplicateElement", elementId="Dot", newId="Copy", copyKeys=True),
                dict(type="RenameElement", elementId="Dot", newId="Original")], None)
    for k in ("Original", "Copy"):
        assert evaluate(tab.doc, "Motion", 10).nodes[k]["image"] == "Next"
    with pytest.raises(Problem):
        tab.change([dict(type="DeleteImage", image="Next")], None)
    tab.history()
    assert not tab.dirty
    tab.history(True)
    with motion.editor():
        save_session(motion, tab)
    assert motion.read("Mini").animations == tab.doc.animations


def test_duration_and_duplicates(motion):
    for n in (216000, 216001):
        raw = ops(op("SetDuration", durationFrames=n))
        if n == 216000:
            apply(motion, "Mini", raw, {})
        else:
            with pytest.raises(Problem):
                apply(motion, "Mini", raw, {})
    k = dict(x=0, y=0, frame=10)
    with pytest.raises(Problem):
        apply(motion, "Mini", ops(op("SetKeys", elementId="Dot", property="position", keys=[k, k])), {})
    assert duration(motion.read("Mini").animations["Motion"]) == 216000
