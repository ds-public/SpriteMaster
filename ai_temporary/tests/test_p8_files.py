"""パーティクルの種類判別、保存、世代管理、途中停止、排他。"""

import json
import shutil
from pathlib import Path

import pytest

from sprite_master.adapters import generations, workspace
from sprite_master.adapters.storage import Storage
from sprite_master.adapters.transactions import recover, save_files
from sprite_master.application.editing import apply, open_session, save_session
from sprite_master.core.model import Problem
from test_p1 import cli
from test_p2 import ops

REF = Path(__file__).parent / "Reference"
PARTS = [
    dict(type="CreateImage", image="Dot", width=8, height=8),
    dict(type="Rectangle", image="Dot", x=2, y=2, width=4, height=4, color="#FFFFFFFF", filled=True),
    dict(type="AddElement", element=dict(id="Dot", image="Dot")),
    dict(type="CreateAnimation", animation="Fade", durationFrames=10),
    dict(type="SetKey", animation="Fade", elementId="Dot", property="scale", key=dict(frame=10, value=0)),
    dict(type="AddBehavior", behavior=dict(id="Burn", loop=True, emitters=[
        dict(id="Core", elementId="Dot", animation=dict(name="Fade"), initial=dict(spread=60))])),
    dict(type="AddBehavior", behavior=dict(id="Pop", random=dict(mode="Fixed", seed=7), emitters=[
        dict(id="Spark", elementId="Dot", emission=dict(rate=0, endTime=0, bursts=[dict(time=0, count=5)]))])),
]


def build(root, target="Fire"):
    store = Storage(root)
    apply(store, target, ops(dict(type="CreateSprite", kind="Particle")), {}, create=True)
    apply(store, target, ops(*PARTS), {})
    return store


@pytest.fixture
def fire(tmp_path):
    shutil.copytree(REF / "Mini", tmp_path / "Mini")
    return build(tmp_path)


def contents(root, target):
    return {p.relative_to(root / target).as_posix(): p.read_bytes()
            for p in (root / target).rglob("*") if p.is_file()}


def test_mixed_layout(tmp_path):
    for place in ("Mini", "Effects/Mini", "Effects/Deep/Mini"):
        shutil.copytree(REF / "Mini", tmp_path / place)
    for place in ("Fire", "Effects/Fire", "Effects/Deep/Fire"):
        build(tmp_path, place)
    found = {i["path"]: i["type"] for i in Storage(tmp_path).list()}
    assert found == {p: "Particle" if p.endswith("Fire") else "CompositeSprite" for p in (
        "Mini", "Effects/Mini", "Effects/Deep/Mini", "Fire", "Effects/Fire", "Effects/Deep/Fire")}
    assert cli(tmp_path, "list", "--type", "particle", "--folder", "Effects")["count"] == 2
    assert cli(tmp_path, "list", "--type", "composite")["count"] == 3
    assert cli(tmp_path, "validate", "--all")["checkedCount"] == 6


@pytest.mark.parametrize("raw,code", [
    (b'{"formatVersion":1}', "INVALID_SCHEMA"), (b'{"type":"Animation","formatVersion":2}', "INVALID_SCHEMA"),
    (b'{"type":["Particle"]}', "INVALID_SCHEMA"), (b"[]", "INVALID_SCHEMA"), (b"{", "INVALID_JSON"),
    (b'{"type":"Particle","formatVersion":2,"elements":[]}', "INVALID_SCHEMA")])
def test_unknown_kind(fire, raw, code):
    path = fire.root / "Fire/Fire.json"
    path.write_bytes(raw)
    item = next(i for i in fire.list() if i["path"] == "Fire")
    assert (item["type"] is None) == ("reason" in item)
    # 一つの破損で、他の対象の一覧を失わない。
    assert {i["path"] for i in fire.list()} == {"Fire", "Mini"}
    with pytest.raises(Problem) as exc:
        fire.read("Fire")
    assert exc.value.code == code
    with pytest.raises(Problem):
        apply(fire, "Fire", ops(dict(type="RemoveBehavior", behaviorId="Pop")), {"confirm": True})
    assert path.read_bytes() == raw


def test_kind_swap(fire):
    """種類だけを書き換えた定義は、どちらの種類としても受け付けない。"""
    for target, kind in (("Fire", "CompositeSprite"), ("Mini", "Particle")):
        path = fire.root / target / f"{target}.json"
        data = json.loads(path.read_bytes())
        path.write_text(json.dumps(data | dict(type=kind)), "utf-8")
        with pytest.raises(Problem) as exc:
            fire.read(target)
        assert exc.value.code == "INVALID_SCHEMA"


def test_round_trip(fire):
    for target in ("Mini", "Fire"):
        session = open_session(fire, target)
        assert fire.plan(session)[0] == {}
        save_session(fire, session)
    # 複合スプライトの保存内容は、種類を追加する前の見本と同じ値のまま。
    data = json.loads((fire.root / "Mini/Mini.json").read_bytes())
    assert data == json.loads((REF / "Mini/Mini.json").read_bytes())
    raw = (fire.root / "Fire/Fire.json").read_bytes()
    assert b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf") and b"\n\t\"elements\"" in raw
    assert apply(fire, "Fire", ops(dict(type="Normalize")), {})["changed"] is False


def test_saved_value_is_used_value(fire):
    path = fire.root / "Fire/Fire.json"
    data = json.loads(path.read_bytes())
    data["behaviors"][0]["emitters"][0]["initial"]["speed"] = dict(min=1.00004, max=2.123456)
    data["behaviors"][1]["random"]["seed"] = 7.0
    path.write_text(json.dumps(data), "utf-8")
    doc = fire.read("Fire")
    assert doc.definition["behaviors"][0]["emitters"][0]["initial"]["speed"] == dict(min=1, max=2.1235)
    assert type(doc.definition["behaviors"][1]["random"]["seed"]) is int


def test_copy_move(fire):
    root = fire.root
    before = contents(root, "Fire")
    cli(root, "duplicate", "Fire", "--to", "Effects/Copy")
    copied = contents(root, "Effects/Copy")
    assert copied.pop("Copy.json") == before["Fire.json"]
    assert copied == {k: v for k, v in before.items() if k != "Fire.json"}
    cli(root, "rename", "Effects/Copy", "--name", "Blaze", "--parent", ".", "--confirm")
    assert fire.read("Blaze").particle and not (root / "Effects/Copy").exists()
    assert contents(root, "Fire") == before


def test_generations(fire):
    root = fire.root
    before = contents(root, "Fire")
    token = cli(root, "backup", "Fire")["id"]
    apply(fire, "Fire", ops(dict(type="RemoveBehavior", behaviorId="Pop")), {"confirm": True})
    assert contents(root, "Fire") != before
    cli(root, "restore", "Fire", "--id", token, "--confirm")
    assert contents(root, "Fire") == before
    session = open_session(fire, "Fire")
    session.change([dict(type="RenameBehavior", behaviorId="Pop", newId="Bang")], None)
    token = generations.autosave(fire, session)
    assert contents(root, "Fire") == before
    cli(root, "recover", "Fire", "--id", token, "--confirm")
    assert [b["id"] for b in fire.read("Fire").definition["behaviors"]] == ["Burn", "Bang"]


@pytest.mark.parametrize("point", ["Prepared", "Applying", "Applied", "Committed"])
def test_interrupted(fire, point):
    """どこで止まっても、復旧後は変更前か変更後のどちらかに揃う。"""
    root = fire.root
    session = open_session(fire, "Fire")
    session.change([dict(type="SetPixel", image="Dot", x=0, y=0, color="#FFFF0000"),
                    dict(type="SetEmitter", behaviorId="Burn", emitterId="Core", values=dict(emission=dict(rate=20)))],
                   None)
    before = contents(root, "Fire")
    changes = fire.plan(session)[0]
    assert len(changes) == 2
    after = before | {k.removeprefix("Fire/"): v for k, v in changes.items()}

    def stop(name):
        if name == point:
            raise KeyboardInterrupt

    try:
        save_files(root, changes, lambda: None, backup=False, checkpoint=stop)
    except KeyboardInterrupt:
        pass
    recover(root)
    assert contents(root, "Fire") in (before, after)
    assert fire.read("Fire").particle


def test_external_change_and_lock(fire):
    session = open_session(fire, "Fire")
    session.change([dict(type="RenameBehavior", behaviorId="Pop", newId="Bang")], None)
    apply(fire, "Fire", ops(dict(type="RenameEmitter", behaviorId="Pop", emitterId="Spark", newId="Ray")), {})
    with pytest.raises(Problem) as exc:
        save_session(fire, session)
    assert exc.value.code == "EXTERNAL_MODIFICATION"
    with fire.access(write=True):
        with pytest.raises(Problem) as exc:
            apply(Storage(fire.root), "Fire", ops(dict(type="Normalize")), {})
    assert exc.value.code == "SESSION_LOCKED"


def test_hash_by_kind(tmp_path):
    """複合スプライトの事前確認の値は、種類の追加前から変えない。"""
    store = Storage(tmp_path)
    plain = workspace.digest("create", "New")
    assert store.create_hash("New") == plain != store.create_hash("New", "Particle")
    dry = cli(tmp_path, "create", "New", "--type", "particle", "--dry-run")
    assert not (tmp_path / "New").exists()
    with pytest.raises(Problem):
        apply(store, "New", ops(dict(type="CreateSprite")), {"expect-operation-hash": dry["operationHash"]}, create=True)
    cli(tmp_path, "create", "New", "--type", "particle", "--expect-operation-hash", dry["operationHash"])
    assert store.read("New").particle
