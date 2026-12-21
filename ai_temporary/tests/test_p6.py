"""Pack の独立期待値と配布形式・照合・復元の試験。"""

from dataclasses import replace
import json

import numpy as np
import pytest

from sprite_master.adapters import delivery
from sprite_master.adapters.generations import encode as dump
from sprite_master.adapters.png_io import encode
from sprite_master.adapters.storage import Storage
from sprite_master.application.exporting import export
from sprite_master.application.verification import verify
from sprite_master.core.atlas import pack
from sprite_master.core.model import Problem
from test_p1 import cli
from test_p2 import work


@pytest.fixture
def source(work):
    folder = work/"Pack"
    (folder/"Elements").mkdir(parents=True)
    doc = json.loads((work/"Mini/Mini.json").read_bytes())
    base = doc["elements"].pop()
    for name, w, h, rgb in [("Body", 128, 64, [40, 80, 128]), ("Eye", 8, 8, [192, 96, 48])]:
        a = np.full((h, w, 4), [*rgb, 255], np.uint8)
        a[0, 0], a[0, -1] = [255, 0, 0, 255], [0, 255, 0, 255]
        a[-1, 0], a[-1, -1] = [0, 0, 255, 255], [255, 255, 0, 255]
        a[1, 1] = [1, 2, 3, 0]
        (folder/f"Elements/{name}.png").write_bytes(encode(a))
        doc["elements"].append(dict(base, id=name, image=name, size=dict(width=w, height=h)))
    (folder/"Pack.json").write_bytes(dump(doc))
    return work


@pytest.mark.parametrize("mode,w,h", [("multiple-of-8", 144, 72), ("power-of-two", 256, 128)])
def test_pack(source, mode, w, h):
    dest = source/"Build/Pack"
    args = "export", "Pack", "--output", str(dest), "--format", "atlas", "--atlas-size-mode", mode, "--verify"
    plan = cli(source, *args, "--dry-run")
    assert not dest.exists() and plan["verifiedImages"] == 2
    cli(source, *args, "--expect-revision", plan["revision"], "--expect-operation-hash", plan["operationHash"])
    atlas = Storage.read_png(dest/"Pack_Atlas.png")
    expected = np.zeros((h, w, 4), np.uint8)
    doc = Storage(source).read("Pack")
    for name, x in [("Body", 0), ("Eye", 130)]:
        raw = doc.images[name]
        a, b = raw.shape[:2]
        for i in range(a+2):
            for j in range(b+2):
                expected[i, x+j] = raw[max(0, min(a-1, i-1)), max(0, min(b-1, j-1))]
    np.testing.assert_array_equal(atlas, expected)
    cli(source, "import", "Restored", "--atlas", str(dest/"Pack.json"))
    restored = Storage(source).read("Restored")
    for key in doc.images:
        np.testing.assert_array_equal(restored.images[key], doc.images[key])
    assert "Build/Pack" not in [r["path"] for r in Storage(source).list()]


def test_sheet(work):
    folder = work/"Mini"
    frames = []
    expected = np.zeros((16, 16, 4), np.uint8)
    for i, name in enumerate(("Red", "Green", "Blue")):
        arr = np.zeros((8, 8, 4), np.uint8)
        arr[..., i] = arr[..., 3] = 255
        expected[i//2*8:i//2*8+8, i%2*8:i%2*8+8] = arr
        (folder/f"Elements/{name}.png").write_bytes(encode(arr))
        frames.append(dict(frame=i*5, value=name))
    (folder/"Animations").mkdir(exist_ok=True)
    (folder/"Animations/Walk.json").write_bytes(dump(dict(type="Animation", formatVersion=2,
                                                         tracks=[dict(elementId="Dot", image=frames)])))
    options = "--animation", "Walk", "--step", "5", "--screen", "8x8"
    cli(work, "export", "Mini", "--format", "sheet", "--output", "Walk.png", "--columns", "2", *options)
    np.testing.assert_array_equal(Storage.read_png(work/"Walk.png"), expected)
    assert [f["frame"] for f in json.loads((work/"Walk.json").read_bytes())["frames"]] == [0, 5, 10]
    cli(work, "export", "Mini", "--format", "sequence", "--output", "Out", "--loop", *options)
    assert sorted(p.name for p in (work/"Out").iterdir()) == ["Walk_000000.png", "Walk_000005.png"]
    cli(work, "render", "Mini", "--sheet", "--output", "R.png", "--columns", "2", *options)
    np.testing.assert_array_equal(Storage.read_png(work/"R.png"), expected)


def test_limits(work):
    cfg = {"limits": {"maxAtlasDimension": 16}}
    a = np.zeros((8, 8, 4), np.uint8)
    for count, w, code in [(1, 24, "ImageTooLarge"), (3, 8, "AreaExceeded"), (2, 8, "PackingFailed")]:
        warnings = []
        with pytest.raises(Problem):
            pack("Test", {str(i): np.resize(a, (8, w, 4)) for i in range(count)}, cfg, "MultipleOf8", warnings)
        assert warnings[0]["value"]["reason"] == code
    assert pack("Test", {"A": a}, cfg, "MultipleOf8", [])[0].shape == (8, 8, 4)
    cli(work, "export", "Mini", "--format", "atlas", "--atlas-size-mode", "bad", "--output", "Build/Mini", status=2)


def test_difference(source):
    doc = Storage(source).read("Pack")
    for stage in ["Pixels", "Render"]:
        if stage == "Pixels":
            a = doc.images["Body"].copy()
            a[1, 1, 0] = 0
            other = replace(doc, images=doc.images | {"Body": a})
        else:
            node = dict(doc.elements[0], position=dict(x=10, y=0))
            other = replace(doc, definition=dict(doc.definition, elements=[node, doc.elements[1]]))
        with pytest.raises(Problem) as exc:
            verify([(doc, other)], "standard", {}, lambda *args: None, [])
        assert exc.value.status == 8 and exc.value.value["stage"] == stage


def test_repeat(source):
    store = Storage(source)
    output = source/"Build/Pack"
    opts = dict(format="elements", output=str(output))
    export(store, "Pack", opts, [], [])
    original = output/"Elements/Body.png"
    stamp = original.stat().st_mtime_ns
    assert len(export(store, "Pack", opts, [], [])["unchangedFiles"]) == 3
    assert original.stat().st_mtime_ns == stamp
    meta = original.with_suffix(".png.meta")
    meta.write_bytes(b"keep")
    opts["format"] = "atlas"
    with pytest.raises(Problem) as exc:
        export(store, "Pack", opts, [], [])
    assert exc.value.status == 7
    export(store, "Pack", dict(opts, confirm=True), [], [])
    assert meta.read_bytes() == b"keep" and not original.exists()
    delivery.manifest(source, output).unlink()
    report = export(store, "Pack", dict(opts, confirm=True, **{"rebuild-manifest": True}), [], [])
    assert len(report["files"]) == 3 and "Elements/Body.png.meta" in report["unmanagedFiles"]
