"""C03・C04・S02 の確認とバックアップ失敗。"""

import hashlib
import json

import pytest

from sprite_master.adapters import generations as gen
from sprite_master.adapters.storage import Storage
from sprite_master.application.editing import apply, open_session, save_session
from sprite_master.core.model import Problem
from test_p1 import cli
from test_p2 import work, ops
from test_p4 import STROKE


def test_c03(work):
    args = "apply", "Tree", "--input", "-"
    raw = ops(dict(type="RemoveElement", elementId="Body"))
    assert cli(work, *args, "--dry-run", raw=raw)["requiresConfirmation"]
    cli(work, *args, raw=raw, status=7)
    cli(work, *args, raw=ops(dict(type="LockElement", elementId="Head")))
    cli(work, *args, "--confirm", raw=raw, status=5)
    cli(work, *args, "--confirm", raw=ops(dict(type="UnlockElement", elementId="Head")))
    assert cli(work, *args, "--confirm", raw=raw)["committed"]


def test_c04(work):
    store = Storage(work)
    path = work/"Mini/Mini.json"
    source = work/"Copy.png"
    source.write_bytes((work/"Mini/Elements/Dot.png").read_bytes())
    raw = ops(dict(type="ImportImage", image="Copy", source=str(source)))
    plan = apply(store, "Mini", raw, {"dry-run": True})
    opts = {"confirm": True, "expect-revision": plan["revision"], "expect-operation-hash": plan["operationHash"]}
    for item in (source, path, None):
        if item:
            old = item.read_bytes()
            item.write_bytes(old+b"\n")
        with pytest.raises(Problem) as exc:
            apply(store, "Mini", raw if item else raw+b" ", opts)
        assert exc.value.status == 6
        if item:
            item.write_bytes(old)
    assert not (work/"Mini/Elements/Copy.png").exists()


def test_s02(work, monkeypatch):
    with Storage(work).editor() as store:
        tab = open_session(store, "Mini")
        for i in range(3):
            tab.change([dict(STROKE, color=f"#0{i+1}FF0000")], None)
            gen.autosave(store, tab)
        old = gen.listing(work, "Mini")

        def fail(*args):
            raise OSError("書き込み失敗")

        monkeypatch.setattr(gen, "replace", fail)
        with pytest.raises(OSError):
            gen.autosave(store, tab)
        with pytest.raises(Problem):
            save_session(store, tab)
        assert gen.listing(work, "Mini") == old
        assert tab.dirty and tab.base.revision == store.read("Mini").revision


def test_manifest(work):
    folder = work/".SpriteMaster/Exports"
    folder.mkdir(parents=True)
    output = "d:/test/mini"
    path = folder/(hashlib.sha256(output.encode()).hexdigest()+".json")
    before = dict(type="ExportManifest", formatVersion=1, source="Mini", output=output,
                  format="Elements", files=[dict(path="Mini.json", hash="sha256:"+"0"*64)])
    path.write_text(json.dumps(before))
    apply(Storage(work), "Mini", ops(dict(type="RenameSprite", newName="Next")), {})
    assert json.loads(path.read_bytes()) == dict(before, source="Next")


def test_dry_preview(work):
    cli(work, "apply", "Mini", "--input", "-", "--dry-run", "--screen", "8x8",
        "--before", "before.png", "--preview", "after.png", "--diff", "delta.png", raw=ops(STROKE))
    assert not Storage(work).read("Mini").images["Dot"].any()
    assert not Storage.read_png(work/"before.png").any()
    assert Storage.read_png(work/"after.png")[0, 0].tolist() == [255, 0, 0, 128]
    assert Storage.read_png(work/"delta.png")[0, 0].tolist() == [255, 0, 255, 255]
    cli(work, "render", "Mini", "--screen", "8x8", "--background-image", "after.png", "--output", "check.png")
    assert (Storage.read_png(work/"after.png") == Storage.read_png(work/"check.png")).all()


def test_pixel_formats(work):
    args = "pixels", "Mini", "--image", "Dot", "--rect", "0,0,3,2"
    assert cli(work, *args, "--format", "indexed")["indices"] == [[0]*3]*2
    text = cli(work, *args, "--format", "text")
    assert [len(s) for s in text["rows"]] == [3, 3]
    assert list(text["colors"].values()) == ["#00000000"]
    cli(work, *args, "--format", "png", "--output", "crop.png")
    assert Storage.read_png(work/"crop.png").shape == (2, 3, 4)
    cli(work, *args, "--point", "0,0", status=2)
