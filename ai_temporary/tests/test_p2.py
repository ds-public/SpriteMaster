"""Tree と Pair の階層・描画・一括変更。期待値は描画実装から生成しない。"""

from dataclasses import replace
from pathlib import Path
import json
import shutil

import numpy as np
import pytest

from sprite_master.adapters.storage import Storage
from sprite_master.core.model import Problem, color_at
from sprite_master.core.scene import Scene
from sprite_master.core.structure import edit
from sprite_master.core.rendering import draw, visible
from test_p1 import cli

REF = Path(__file__).parent / "Reference"
FRONT = ["Head", "RHand", "RArm", "LHand", "LArm", "Body"]


@pytest.fixture
def work(tmp_path):
    for name in ("Mini", "Tree", "Pair", "Other/Pair"):
        shutil.copytree(REF / name, tmp_path / name)
    return tmp_path


def fixture(name="Tree"):
    return Storage(REF).read(name)


def change(doc, key, **values):
    return edit(doc, dict(type="SetElement", elementId=key, values=values), (384, 216), [])[0]


def ops(*operations):
    return json.dumps(dict(type="Operations", formatVersion=2, operations=list(operations))).encode()


def test_anchor():
    doc = change(fixture("Pair"), "LHand", size=dict(width=16, height=16),
                 anchor=dict(x=0, y=1), pivot=dict(x=.5, y=.5))
    doc = change(doc, "RHand", visible=False)
    scene = Scene(doc, 384, 216)
    assert scene.geometry == (-8, 208, 8, 224)
    assert scene.items[0].sample_at(.5, 215.5) == (4.25, 4.25)
    doc = replace(doc, images={"Glove": np.full((16, 16, 4), 255, np.uint8)})
    scene = Scene(doc, 384, 216)
    assert scene.items[0].sample_at(.5, 215.5) == (8.5, 8.5)
    assert np.count_nonzero(draw(scene)[..., 3]) == 64


def test_branches():
    tree = fixture()
    assert Scene(tree, 64, 64).hit(1, 1) == FRONT
    tree = change(tree, "RHand", priority=-1)
    assert Scene(tree, 64, 64).hit(1, 1) == ["Head", "RArm", "RHand", *FRONT[3:]]
    tree = change(tree, "RArm", flipX=True)
    assert "RHand" in Scene(tree, 64, 64).hit(-1, 1)
    for attr in (dict(scale=0), dict(visible=False)):
        assert "RHand" not in Scene(change(tree, "RArm", **attr), 64, 64).hit(-1, 1)
    tree = edit(tree, dict(type="SetElementImage", elementId="RArm", image=None), None, [])[0]
    assert Scene(tree, 64, 64).hit(-1, 1) == ["RHand"]


def test_snap():
    tree = fixture()
    for name, x in zip(("Body", "RArm", "RHand"), (10.4, 5.4, 2.4)):
        tree = change(tree, name, position=dict(x=x, y=0))
    scene = Scene(tree, 64, 64)
    assert [d.box[0] for d in scene.items if d.key in ("Body", "RArm", "RHand")] == [10, 16, 18]
    scene = Scene(change(tree, "Body", position=dict(x=-2.5, y=3.5)), 64, 64)
    assert scene.items[0].box[:2] == (-3, 4)


def test_color():
    doc = fixture("Mini")
    pixels = doc.images["Dot"].copy()
    pixels[0, :2] = [[255, 0, 0, 255], [0, 0, 255, 0]]
    doc = replace(doc, images={"Dot": pixels})
    scene = Scene(change(doc, "Dot", position=dict(x=-.5, y=0)), 8, 8, pixel_snap=False)
    assert color_at(draw(scene, linear=True), 0, 0) == "#80FF0000"
    assert color_at(pixels, 1, 0) == "#000000FF"
    pixels[0, 0, 3] = 1
    assert not draw(Scene(change(doc, "Dot", color="#01FFFFFF"), 8, 8)).any()


@pytest.mark.parametrize("group", [False, True])
def test_overlap(group):
    doc = change(fixture("Pair"), "RHand", position=dict(x=0, y=0))
    doc.definition["useGroupOpacity"] = group
    scene = Scene(doc, 8, 8)
    for additive in (True, False):
        frame = draw(scene, opacity=.25, additive=additive, background=(0, 0, 0, 255))
        assert (frame[..., :3] == (128 if additive else 64 if group else 112)).all()


@pytest.mark.parametrize("linear", [True, False])
def test_bands(linear):
    doc = change(fixture(), "Body", position=dict(x=80, y=120), rotation=31, scale=2)
    scene = Scene(doc, 190, 216)
    expected = draw(scene, linear=linear, band=216)
    assert expected.any()
    for height in (1, 128):
        assert np.array_equal(draw(scene, linear=linear, band=height), expected)


def test_limits():
    doc = fixture()
    for number in (1e-200, 1e200):
        tree = change(change(doc, "Body", scale=number), "LArm", scale=number)
        with pytest.raises(Problem, match="基本姿勢"):
            Scene(tree, 8, 8)
    assert not Scene(change(doc, "Body", scale=0), 8, 8).items
    assert visible(Scene(change(doc, "Body", visible=False), 8, 8)) is None


def test_deep():
    doc = fixture("Mini")
    template = doc.elements[0]
    nodes = [template | dict(id=str(i), parentId=str(i-1) if i else None, image=None)
             for i in reversed(range(1500))]
    doc = replace(doc, definition=doc.definition | dict(elements=nodes)).check()
    assert len(Scene(doc, 16, 16).poses) == 1501
    nodes[-1]["parentId"] = "1"
    with pytest.raises(Problem):
        replace(doc).check()


def test_queries(work):
    assert cli(work, "order", "Tree")["elementIds"] == FRONT
    assert cli(work, "tree", "Tree", "--element", "RArm")["roots"][0]["children"][0]["elementId"] == "RHand"
    assert cli(work, "get", "Tree", "--element", "Head")["element"]["priority"] == 2
    assert cli(work, "hit", "Tree", "--point", "3,3")["elementIds"] == FRONT
    assert cli(work, "bounds", "Tree", "--mode", "visible")["bounds"]["width"] == 32
    cli(work, "create", "New/Unit")
    assert cli(work, "info", "New/Unit")["elementCount"] == 0
    for args in [("create", "Tree"), ("get", "Tree", "--element", "Missing"),
                 ("order", "Missing"), ("tree", "Tree", "--element", "Missing")]:
        cli(work, *args, status=3)
    cli(work, "bounds", "Tree", "--mode", "bad", status=2)
    cli(work, "hit", "Tree", "--point", "bad", status=2)
    paths = ("Pair/Elements/Glove.png", "Other/Pair/Elements/Glove.png")
    result = cli(work, "compare", *paths, "--fail-on-difference", status=8)
    assert result["changedPixels"] == 64
    assert cli(work, "compare", *paths, "--tolerance", "255")["identical"]
    cli(work, "compare", *paths, "--align", "bad", status=2)
    cli(work, "render", "Tree", "--area", "bounds", "--output", "tree.png")
    assert cli(work, "compare", "tree.png", "Tree/Elements/Head.png")["identical"]


def test_sequence(work):
    args = ("apply", "Tree", "--input", "-")
    lock = dict(type="LockElement", elementId="Head")
    cli(work, *args, raw=ops(lock))
    patch = dict(type="SetElement", elementId="Head", values={"priority": -1})
    seq = ops(lock | dict(type="UnlockElement"), patch, lock)
    assert cli(work, *args, "--dry-run", raw=seq)["requiresConfirmation"]
    cli(work, *args, raw=seq, status=7)
    cli(work, *args, "--confirm", raw=seq)
    assert cli(work, "order", "Tree")["elementIds"][-1] == "Head"
    assert "Head" not in cli(work, "hit", "Tree", "--point", "2,2")["elementIds"]
    before = Storage(work).read("Tree")
    failed = cli(work, *args, raw=ops(dict(type="SetBlendMode", blendMode="Additive"), patch), status=5)
    assert failed["failedOperationIndex"] == 1
    assert Storage(work).read("Tree").revision == before.revision
