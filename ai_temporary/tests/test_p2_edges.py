"""正解の画素値と保存障害を独立に検証する。"""

from dataclasses import replace
import shutil

import numpy as np
import pytest

from sprite_master.adapters import transactions
from sprite_master.adapters.storage import Storage
from sprite_master.application.editing import open_session, save_session
from sprite_master.application.preview import compare
from sprite_master.core.model import Problem
from sprite_master.core.rendering import draw, visible
from sprite_master.core.scene import Scene
from test_p2 import REF, change, fixture


def test_hidden_pixel_selection():
    doc = change(fixture(), "Head", color="#FFFFFFFF")
    pixels = doc.images["Head"].copy()
    pixels[31, 0] = 0
    doc = replace(doc, images=doc.images | {"Head": pixels})
    doc = change(doc, "RHand", color="#00000000")
    scene = Scene(doc, 64, 64)
    assert scene.hit(.5, .5)[0] == "RHand"
    assert scene.hit(.5, .5, True)[0] == "Head"
    assert scene.hit(.5, 0) == []
    assert scene.hit(32, 12) == []
    assert scene.hit(0, 32)[0] == "Head"


def test_color_and_visible():
    doc = change(fixture("Pair"), "LHand", color="#80FF0000")
    scene = Scene(doc, 8, 8)
    assert scene.geometry == visible(scene) == (0, 0, 16, 8)
    frame = draw(scene, blend=(0, 255, 0, 0), factor=1.)
    assert frame[0, 0].tolist() == [0, 255, 0, 128]
    assert visible(scene, opacity=0.) is None
    with pytest.raises(Problem):
        draw(scene, additive=True, background=(0, 0, 0, 0))


def test_alignment():
    a = np.zeros((4, 2, 4), np.uint8)
    b = np.zeros((2, 4, 4), np.uint8)
    a[1, 0, 0] = 8
    b[1, 2, 3] = 10
    diff, mask = compare(a, b, {"size-mode": "pad", "output": "diff.png", "diff-mode": "absolute"})
    assert diff["changedBounds"] == dict(x=1, y=1, width=2, height=2)
    assert mask[2, 2].tolist() == [10, 10, 10, 255]
    diff, _ = compare(a, b, {"size-mode": "intersection", "ignore-transparent-rgb": True})
    assert diff["changedPixels"] == 1 and diff["width"] == diff["height"] == 2


def test_real_recovery(tmp_path, monkeypatch):
    shutil.copytree(REF / "Pair", tmp_path / "Pair")
    store = Storage(tmp_path)
    original = transactions.replace

    def fail(dest, data):
        if dest == tmp_path / "Pair/Elements/Right.png":
            raise OSError("write interrupted")
        original(dest, data)

    with store.editor():
        session = open_session(store, "Pair")
        session.change([dict(type="MakeImageUnique", elementId="RHand", newName="Right"),
                        dict(type="LockImage", image="Right")], (384, 216))
        monkeypatch.setattr(transactions, "replace", fail)
        with pytest.raises(Problem, match="保存できません"):
            save_session(store, session)
        assert session.dirty
        assert store.read("Pair").revision == session.base.revision
        assert not (tmp_path / "Pair/Editor.json").exists()
        assert not (tmp_path / "Pair/Elements/Right.png").exists()
