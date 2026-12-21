"""制作データの世代と管理情報を別プロセスから照合する。"""

import json

import pytest

from sprite_master.adapters import generations as gen
from sprite_master.adapters.storage import Storage
from sprite_master.application.editing import apply, open_session
from sprite_master.core.model import Problem
from test_p1 import cli
from test_p2 import work, ops
from test_p4 import motion, STROKE


def test_paths(work):
    root = work
    cli(root, "duplicate", "Mini", "--to", "Players/Blue")
    cli(root, "duplicate", "Mini", "--to", "Players/Blue", status=3)
    cli(root, "rename", "Players/Blue", "--parent", "Players/Blue/Sub", status=3)
    token = cli(root, "backup", "Players/Blue")["id"]
    settings = root/".SpriteMaster/Settings.json"
    settings.write_text('{"recent":["Players/Blue"]}')
    args = "rename", "Players/Blue", "--name", "Azure", "--parent", "Characters"
    check = cli(root, *args, "--dry-run")
    cli(root, *args, "--expect-revision", check["revision"], "--expect-operation-hash", check["operationHash"])
    assert json.loads(settings.read_bytes())["recent"] == ["Characters/Azure"]
    assert not (root/"Players/Blue").exists()
    dest = "Characters/Azure"
    assert token in {i["id"] for i in cli(root, "backups", dest)["items"]}
    cli(root, "apply", dest, "--input", "-", raw=ops(STROKE))
    args = "restore", dest, "--id", token
    cli(root, *args, status=7)
    cli(root, *args, "--confirm")
    assert not Storage(root).read(dest).images["Dot"].any()
    cli(root, "recover", dest, "--id", token, status=3)
    for cmd in ("backup", "backups"):
        cli(root, cmd, "Bad", status=3)


def test_auto_generations(motion):
    tab = open_session(motion, "Mini")
    before = tab.base.revision
    with motion.editor():
        assert gen.autosave(motion, tab) is None
        for i in range(4):
            tab.change([dict(STROKE, color=f"#0{i+1}FF0000")], None)
            token = gen.autosave(motion, tab)
        records = gen.listing(motion.root, "Mini")
        assert [r["kind"] for r in records].count("AutoSave") == 3
        assert [r["kind"] for r in records].count("Backup") == 1
        assert tab.dirty and motion.read("Mini").revision == before
    cli(motion.root, "recover", "Mini", "--id", token, "--confirm")
    assert motion.read("Mini").images["Dot"][0, 0, 3] == 4


def test_settings(work):
    store = Storage(work)
    def update(*items, target="Mini"):
        return apply(store, target, ops(*items), {"confirm": True})
    update(dict(type="SetProject", values={"preview": {"width": 32}}), target=".")
    update(dict(type="SetEditor", values={"referenceImage": "guide.png"}))
    assert store.read("Mini").editor["referenceImage"] == "guide.png"
    path = work/"Mini/Editor.json"
    path.write_bytes(b"bad")
    reset = dict(type="ResetEditor")
    with pytest.raises(Problem):
        update(reset, dict(type="DeleteUnusedImages"))
    assert path.read_bytes() == b"bad"
    update(reset)
    assert not path.exists()
    assert any(p.read_bytes() == b"bad" for p in work.glob(".SpriteMaster/Generations/*/Data/Editor.json"))
    raw = dict(type="Normalize")
    update(raw)
    assert not update(raw)["changed"]


def test_cleanup(motion):
    def perform(*items):
        return apply(motion, "Mini", ops(*items), {"confirm": True})
    perform(dict(type="RemoveElement", elementId="Bone"))
    perform(dict(type="ReplaceElementReferences", sourceElementId="Bone", targetElementId="Dot"))
    assert len(motion.read("Mini").animations["Motion"]["tracks"]) == 1
    perform(dict(type="RemoveElement", elementId="Dot"), dict(type="RemoveOrphanTracks"),
            dict(type="DeleteUnusedImages"))
    doc = motion.read("Mini")
    assert not doc.images and not doc.animations["Motion"]["tracks"]
