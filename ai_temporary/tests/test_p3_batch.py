"""P3 の全操作を事前確認・確定・不正入力で照合する。"""

import json

import numpy as np
import pytest

from sprite_master.adapters.png_io import encode
from sprite_master.adapters.storage import Storage
from sprite_master.adapters.workspace import inventory
from sprite_master.application.editing import apply
from sprite_master.core.images import IMAGE_OPS
from sprite_master.core.model import Problem
from sprite_master.core.palettes import complete, palette_hash
from test_p2 import work, ops
from test_p3 import BIND, CREATE, WHITE, BLACK, BLUE, RED, PIXEL, PAIR, cli


def test_all(work):
    storage = Storage(work)
    ref = work / "External.png"
    ref.write_bytes(encode(np.zeros((8, 9, 4), np.uint8)))
    data = work / "sample.json"
    data.write_text(json.dumps(dict(type="Palette", formatVersion=2, maxColors=4, colors=PAIR)))
    rect = dict(x=0, y=0, width=3, height=2)
    point = dict(x=0, y=0)
    rep = {"from": WHITE, "to": RED}
    batch = [
        CREATE, BIND,
        dict(type="DuplicatePalette", palette="BW", newName="Temp"),
        dict(type="RenamePalette", palette="Temp", newName="Renamed"),
        dict(type="SetPaletteName", palette="Renamed", name="白黒"), dict(type="SetPaletteMemo", palette="Renamed", memo="説明"),
        dict(type="DeletePalette", palette="Renamed"),
        dict(type="ImportPalette", palette="Other", source=str(data)),
        dict(type="ExportPalette", palette="Other", output=str(work/"out.json")),
        dict(type="SetPaletteLimit", palette="Other", maxColors=16),
        dict(type="AddPaletteColor", palette="Other", name="a", color=BLUE),
        dict(type="SetPaletteColor", palette="Other", name="a", color=RED),
        dict(type="RenamePaletteColor", palette="Other", name="a", newName="b"),
        dict(type="ReorderPaletteColor", palette="Other", name="b", index=1),
        dict(type="RemovePaletteColor", palette="Other", name="b"),
        dict(type="RemovePaletteBinding"),
        dict(type="CreateImage", image="New", width=8, height=8),
        dict(type="ImportImage", image="Input", source=str(ref)),
        dict(type="DuplicateImage", image="New", newName="Clone"),
        dict(type="RenameImage", image="New", newName="Renamed"),
        dict(type="DeleteImage", image="Clone"),
        dict(type="ResizeImage", width=16, height=8, filter="Bilinear"),
        dict(type="ResizeCanvas", width=16, height=16),
        dict(type="ClearImage", color=RED),
        dict(type="SetPixels", pixels=[dict(point, color=BLACK)]),
        dict(type="DrawPixelMap", palette="BW", colors=dict(A="0"), rows=["A"]),
        dict(type="DrawIndexedMap", palette="BW", indices=[[1, 2, None]],
             expectedPaletteHash=palette_hash(complete(CREATE))),
        dict(type="Stroke", color=RED, points=[point]),
        dict(type="Erase", points=[point]),
        dict(type="Line", color=RED, x1=-5, y1=0, x2=2, y2=5),
        dict(type="Rectangle", color=BLACK, **rect, filled=False),
        dict(type="Ellipse", color=WHITE, **rect, filled=True),
        dict(type="Fill", **point, color=RED),
        dict(type="ReplaceColor", **rep),
        dict(type="ReplaceColors", replacements=[rep]),
        dict(type="Gradient", rect=rect, startColor=WHITE, endColor=BLACK, axis="Y"),
        dict(type="CopyRegion", rect=rect, buffer="box"),
        dict(type="PasteRegion", buffer="box", x=1, y=1, flipX=True),
        dict(type="MoveRegion", rect=rect, x=2, y=1),
        dict(type="ClearRegion", rect=rect),
        dict(type="FlipRegion", rect=rect, axis="Y"),
        dict(type="RotateRegion", degrees=90),
        dict(type="CopyFromImage", sourceImage="Input", sourceRect=rect, **point),
        dict(type="CopyFromSprite", sourceSprite="Pair", sourceImage="Glove", sourceRect=rect, **point),
        dict(type="ExtractPalette", palette="Extract", maxColors=4),
        dict(type="QuantizeImage", palette="BW", dithering="Bayer4x4"),
    ]
    assert len(batch) == 46 and {o["type"] for o in batch} == set(IMAGE_OPS)
    saved = inventory(work, "Mini")
    for item in batch:
        with pytest.raises(Problem) as exc:
            apply(storage, "Mini", ops(PIXEL, dict(item, bad=True)), {"image": "Dot"})
        assert exc.value.code == "INVALID_SCHEMA"
    args = "apply", "Mini", "--input", "-", "--image", "Dot"
    dry = cli(work, *args, "--dry-run", raw=ops(*batch))
    assert dry["operationCount"] == 46 and dry["requiresConfirmation"]
    assert saved == inventory(work, "Mini") and not (work/"out.json").exists()
    opts = "--expect-operation-hash", dry["operationHash"], "--expect-revision", dry["revision"]
    result = cli(work, *args, *opts, "--confirm", raw=ops(*batch))
    assert result["committed"] and result["changedPixels"] == dry["changedPixels"]
    assert set(storage.palettes()) == {"BW", "Other", "Extract"}
    assert set(storage.read("Mini").images) == {"Dot", "Input", "Renamed"}
    assert json.loads((work/"out.json").read_bytes())["colors"] == complete(CREATE)["colors"]


def test_dependencies(work):
    storage = Storage(work)
    raw = ops(dict(type="CopyFromSprite", image="Dot", sourceSprite="Pair", sourceImage="Glove",
                   sourceRect=dict(x=0, y=0, width=1, height=1), x=0, y=0))
    plan = apply(storage, "Mini", raw, {"dry-run": True})
    apply(storage, "Pair", ops(dict(PIXEL, image="Glove")), {})
    with pytest.raises(Problem) as exc:
        apply(storage, "Mini", raw, {"expect-revision": plan["revision"]})
    assert exc.value.status == 6
    apply(storage, ".", ops(CREATE), {})
    before = inventory(work, "Mini")
    with pytest.raises(Problem) as exc:
        apply(storage, "Mini", ops(PIXEL, dict(type="DrawIndexedMap", palette="BW", image="Dot",
              indices=[[1]], expectedPaletteHash="sha256:"+"0"*64)), {})
    assert exc.value.status == 6 and inventory(work, "Mini") == before


def test_animation_refs(work):
    storage = Storage(work)
    apply(storage, ".", ops(CREATE), {})
    apply(storage, "Other/Pair", ops(BIND), {})
    path = work/"Other/Pair/Animations/Idle.json"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"{}")
    prior = inventory(work, "Other/Pair")
    rename = ops(dict(type="RenamePalette", palette="BW", newName="Mono"))
    invalid = work/"Mini/Editor.json"
    invalid.write_bytes(b"invalid")
    with pytest.raises(Problem):
        apply(storage, ".", rename, {})
    assert inventory(work, "Other/Pair") == prior
    invalid.write_bytes(b'{"type":"Editor","formatVersion":1}')
    apply(storage, ".", rename, {})
    assert json.loads((path.parent.parent/"Editor.json").read_bytes())["palette"]["name"] == "Mono"
    after = inventory(work, "Other/Pair")
    for key, raw in prior.items():
        if not key.endswith("Editor.json") and not key.startswith("Palettes/"):
            assert after[key] == raw
    with pytest.raises(Problem):
        apply(storage, "Other/Pair", ops(dict(PIXEL, image="Glove")), {})


def test_rename_locked(work):
    storage = Storage(work)
    result = apply(storage, "Pair", ops(dict(type="LockImage", image="Glove"),
                   dict(type="RenameImage", image="Glove", newName="Both")), {})
    assert result["changedPixels"] == 0
    doc = storage.read("Pair")
    assert doc.locks["images"] == ["Both"]
    assert [e["image"] for e in doc.elements] == ["Both", "Both"]
    with pytest.raises(Problem) as error:
        apply(storage, "Pair", ops(dict(PIXEL, image="Both")), {})
    assert error.value.status == 5
