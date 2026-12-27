"""P2 の操作列を保存後の実データで照合する。"""

import shutil

import numpy as np
import pytest

from sprite_master.adapters.storage import Storage
from sprite_master.application.editing import apply, open_session, save_session
from sprite_master.core.model import Problem
from sprite_master.core.scene import Scene
from sprite_master.core.structure import STRUCTURE, edit
from test_p2 import REF, ops


@pytest.fixture
def store(tmp_path):
    shutil.copytree(REF / "Tree", tmp_path / "Tree")
    return Storage(tmp_path)


def test_create(store):
    raw = ops(dict(type="CreateSprite"))
    assert apply(store, "Empty", raw, {"dry-run": True})["changed"]
    assert not (store.root / "Empty").exists()
    assert apply(store, "Empty", raw, {})["committed"]
    for name in ("Elements", "Animations"):
        assert (store.root / "Empty" / name).is_dir()
    with pytest.raises(Problem):
        apply(store, "Empty", raw, {})


def test_bulk(store):
    raw = ops(
        dict(type="SetGroupOpacity", enabled=True),
        dict(type="SetBlendMode", blendMode="Additive"),
        dict(type="AddElement", element=dict(id="Bone")),
        dict(type="SetElementImage", elementId="Bone", image="Body"),
        dict(type="SetElement", elementId="Bone", values=dict(size=dict(width=20, height=10))),
        dict(type="ReparentElement", elementId="Bone", parentId="Body"),
        dict(type="RenameElement", elementId="Body", newId="Root"),
        dict(type="ReorderElement", elementId="Bone", index=0),
        dict(type="DuplicateElement", elementId="RArm", newId="Arm", includeChildren=True,
             copyImages=True, idMap={"RHand": "Hand"}),
        dict(type="DuplicateElements", elementId="Head", count=2, idPrefix="Head", digits=2),
        dict(type="MakeImageUnique", elementId="Bone", newName="Custom"),
        dict(type="LockImage", image="Custom"),
        dict(type="LockElement", elementId="Hand"),
    )
    result = apply(store, "Tree", raw, {})
    assert result["changedPixels"] == 3 * 32 * 32
    assert len(result["idMaps"]) == 3
    doc = store.read("Tree")
    assert doc.definition["useGroupOpacity"] and doc.definition["blendMode"] == "Additive"
    assert doc.children["Root"][0] == "Bone"
    assert doc.nodes["Hand"]["parentId"] == "Arm"
    assert doc.nodes["Hand"]["image"] != "RHand"
    assert doc.nodes["Head01"]["image"] == "Head"
    assert doc.locks == dict(images=["Custom"], elements=["Hand"])
    with pytest.raises(Problem) as error:
        apply(store, "Tree", ops(dict(type="RemoveElement", elementId="Arm")), {"confirm": True})
    assert error.value.status == 5
    raw = ops(dict(type="UnlockElement", elementId="Hand"), dict(type="UnlockImage", image="Custom"),
              dict(type="RemoveElement", elementId="Arm"))
    apply(store, "Tree", raw, {"confirm": True})
    fresh = store.read("Tree")
    assert "Hand" not in fresh.nodes and "Arm" not in fresh.nodes
    assert fresh.images.keys() == doc.images.keys()


def test_reparent(store):
    doc = store.read("Tree")
    screen = (384, 216)
    for key, values in (("RArm", dict(flipY=True, scale=2, rotation=60)),
                        ("LArm", dict(flipX=True, scale=.5, rotation=25))):
        doc = edit(doc, dict(type="SetElement", elementId=key, values=values), screen, [])[0]
    op = dict(type="ReparentElement", elementId="RHand", parentId="LArm")
    after = edit(doc, op, screen, [])[0]
    np.testing.assert_allclose(Scene(after, *screen).poses["RHand"].matrix,
                               Scene(doc, *screen).poses["RHand"].matrix, atol=1e-12)
    doc = edit(doc, dict(type="SetElement", elementId="LArm", values=dict(scale=0)), screen, [])[0]
    with pytest.raises(Problem, match="拡縮"):
        edit(doc, op, screen, [])
    assert edit(doc, op | dict(keepWorldTransform=False), screen, [])[0].nodes["RHand"]["parentId"] == "LArm"


def test_denials(store):
    failures = [
        dict(type="CreateSprite"), dict(type="SetGroupOpacity", enabled=5),
        dict(type="SetBlendMode", blendMode="Bad"), dict(type="SetDescription", name=""), dict(type="AddElement", element=dict(id="head")),
        dict(type="SetElement", elementId="Unknown", values=dict(scale=1)),
        dict(type="RemoveElement", elementId="Body"),
        dict(type="RenameElement", elementId="Body", newId="rarm"),
        dict(type="ReparentElement", elementId="Body", parentId="Head"),
        dict(type="ReorderElement", elementId="Body", index=1),
        dict(type="SetElementImage", elementId="Head", image="Unknown"),
        dict(type="DuplicateElement", elementId="Body", newId="Head"),
        dict(type="DuplicateElements", elementId="Body", count=4096, idPrefix="Body"),
        dict(type="MakeImageUnique", elementId="Body", newName="head"),
        dict(type="LockElement", elementId="Unknown"), dict(type="UnlockElement", elementId="Body"),
        dict(type="LockImage", image="Unknown"), dict(type="UnlockImage", image="Body"),
    ]
    assert {op["type"] for op in failures} == set(STRUCTURE) - {"SetPixel"}
    before = store.read("Tree")
    for op in failures:
        with pytest.raises(Problem):
            apply(store, "Tree", ops(op), {})
    assert store.read("Tree").revision == before.revision


def test_animation_editable(store):
    folder = store.root / "Tree/Animations"
    folder.mkdir()
    path = folder / "Idle.json"
    path.write_bytes(b'{"type":"Animation","formatVersion":2,"tracks":[]}')
    assert store.read("Tree").readonly is None
    apply(store, "Tree", ops(dict(type="RenameElement", elementId="Head", newId="Hat")), {})
    assert "Hat" in store.read("Tree").nodes


def test_structural_undo(store):
    with store.editor():
        s = open_session(store, "Tree")
        s.change([dict(type="MakeImageUnique", elementId="Head", newName="Other")], (384, 216))
        s.history()
        assert not s.dirty and "Other" not in s.doc.images
        s.history(redo=True)
        save_session(store, s)
        assert store.read("Tree").nodes["Head"]["image"] == "Other"
