"""パーティクルの出力、再出力、再取り込み、描画一致検証。"""

import json

import numpy as np
import pytest
from PIL import Image

from sprite_master.adapters import atlas_io
from sprite_master.adapters.workspace import checked
from sprite_master.application.editing import apply
from sprite_master.application.exporting import export
from sprite_master.application.preview import simulate
from sprite_master.application.verification import amount, moments, replay, verify, views
from sprite_master.core.model import Problem
from test_p1 import cli
from test_p2 import ops
from test_p8_files import contents, fire


def out(store, fmt, dest, target="Fire", **opts):
    notes = []
    report = export(store, target, {"format": fmt, "output": str(dest)} | opts, notes, [])
    return report, [n["code"] for n in notes]


def states(doc):
    return [simulate(doc, dict(behavior=b, seed="5", time=t)) for b in ("Burn", "Pop") for t in ("0", "0.3", "0.95")]


@pytest.mark.parametrize("fmt", ["elements", "atlas"])
def test_package(fire, tmp_path, fmt):
    source = fire.read("Fire")
    dest = tmp_path/"Build/Fire"
    report, _ = out(fire, fmt, dest, verify=True, **{"verify-mode": "detailed"})
    assert report["verifiedComparisons"] == report["verificationPlan"]["plannedComparisons"] > 20
    assert report["verifiedImages"] == 1
    files = contents(tmp_path/"Build", "Fire")
    assert set(files) == {"Fire.json", "Animations/Fade.json"} | (
        {"Elements/Dot.png"} if fmt == "elements" else {"Fire_Atlas.json", "Fire_Atlas.png"})
    data = checked(files["Fire.json"], "Particle")
    assert ("atlas_image" in data) == (fmt == "atlas")
    assert data["behaviors"] == source.definition["behaviors"]
    # 同じ内容の再出力は何も変えず、制作元の変更だけを反映する。
    assert out(fire, fmt, dest)[0]["unchangedFiles"] and contents(tmp_path/"Build", "Fire") == files
    apply(fire, "Fire", ops(dict(type="SetBehavior", behaviorId="Burn", values=dict(duration=2))), {})
    with pytest.raises(Problem) as exc:
        out(fire, fmt, dest)
    assert exc.value.code == "CONFIRMATION_REQUIRED"
    report, _ = out(fire, fmt, dest, confirm=True)
    assert [p.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for p in report["replacedFiles"]] == ["Fire.json"]
    (dest/"Fire.json").write_bytes(b"edited")
    with pytest.raises(Problem) as exc:
        out(fire, fmt, dest, confirm=True)
    assert exc.value.code == "EXTERNAL_MODIFICATION" and (dest/"Fire.json").read_bytes() == b"edited"


def test_round_trip(fire, tmp_path):
    source = fire.read("Fire")
    out(fire, "atlas", tmp_path/"Build/Fire")
    path = str(tmp_path/"Build/Fire/Fire.json")
    loaded, _ = atlas_io.load(path, fire.root, [])
    assert loaded.particle and loaded.readonly == "ATLAS_READ_ONLY" and states(loaded) == states(source)
    cli(fire.root, "import", "Copy/Fire", "--atlas", path)
    copy = fire.read("Copy/Fire")
    assert copy.definition == source.definition and states(copy) == states(source)
    assert all(np.array_equal(copy.images[k], v) for k, v in source.images.items())
    out(fire, "elements", tmp_path/"Other/Fire")
    assert contents(tmp_path/"Other", "Fire") == contents(fire.root, "Fire")


def test_excluded_animation(fire, tmp_path):
    for opts in ({"no-animations": True}, {"animations": "Missing"}):
        with pytest.raises(Problem) as exc:
            out(fire, "elements", tmp_path/"Build/Fire", **opts)
        assert exc.value.code == "ANIMATION_IN_USE" and "Burn/Core" in str(exc.value)
        assert not (tmp_path/"Build").exists()
    apply(fire, "Fire", ops(dict(type="CreateAnimation", animation="Spare"),
                            dict(type="CreateImage", image="Unused", width=8, height=8)), {})
    out(fire, "elements", tmp_path/"Build/Fire", animations="Fade")
    assert set(contents(tmp_path/"Build", "Fire")) == {"Fire.json", "Elements/Dot.png", "Animations/Fade.json"}


def test_mixed_batch(fire, tmp_path):
    apply(fire, "Mini", ops(dict(type="SetPixel", image="Dot", x=0, y=0, color="#FFFF0000")), {})
    report, _ = out(fire, "atlas", tmp_path/"Build", ".", batch=True, verify=True)
    assert report["targets"] == ["Fire", "Mini"]
    kinds = {n: json.loads((tmp_path/f"Build/{n}/{n}.json").read_bytes())["type"] for n in ("Fire", "Mini")}
    assert kinds == dict(Fire="Particle", Mini="CompositeSprite")


def sheet(path):
    data = checked(path.with_suffix(".json").read_bytes(), "SpriteSheet")
    with Image.open(path) as image:
        return data, np.array(image)


def test_images(fire, tmp_path):
    view = {"behavior": "Burn", "seed": "5", "screen": "64x64"}
    report, _ = out(fire, "sheet", tmp_path/"A.png", **view, step="15", columns="2")
    assert (report["behavior"], report["seed"], report["loop"]) == ("Burn", 5, True)
    data, pixels = sheet(tmp_path/"A.png")
    assert [(c["frame"], c["time"]) for c in data["frames"]] == [(0, 0), (1, .25), (2, .5), (3, .75)]
    assert pixels.shape == (128, 128, 4)
    out(fire, "sequence", tmp_path/"Seq", **view, step="15")
    assert sorted(p.name for p in (tmp_path/"Seq").iterdir()) == [f"Burn_{i:06d}.png" for i in range(4)]
    out(fire, "png", tmp_path/"B.png", **view, time="0.25")
    for path in (tmp_path/"Seq/Burn_000001.png", tmp_path/"B.png"):
        with Image.open(path) as image:
            assert np.array_equal(np.array(image), pixels[:64, 64:])
    # 1 回再生は、最後の粒子が消えるまでを既定の範囲とする。
    out(fire, "sheet", tmp_path/"P.png", behavior="Pop", step="30", columns="2", area="bounds")
    data, _ = sheet(tmp_path/"P.png")
    assert [c["time"] for c in data["frames"]] == [0, .5]
    out(fire, "sheet", tmp_path/"F.png", animation="Fade", step="5", columns="3", area="bounds")
    data, _ = sheet(tmp_path/"F.png")
    assert [c["frame"] for c in data["frames"]] == [0, 5, 10] and "time" not in data["frames"][0]


def test_seed_is_reported(fire, tmp_path):
    view = {"behavior": "Burn", "time": "0.9"}
    seed = out(fire, "png", tmp_path/"A.png", **view)[0]["seed"]
    out(fire, "png", tmp_path/"B.png", **view, seed=str(seed))
    assert (tmp_path/"A.png").read_bytes() == (tmp_path/"B.png").read_bytes()


@pytest.mark.parametrize("fmt,opts,error", [
    ("elements", {"behavior": "Burn"}, ValueError), ("atlas", {"seed": "1"}, ValueError),
    ("sheet", {"behavior": "Burn", "animation": "Fade"}, ValueError), ("sheet", {"time": "1"}, ValueError),
    ("png", {"from": "0"}, ValueError), ("png", {"frame": "1"}, ValueError), ("png", {"behavior": "No"}, Problem),
    ("sheet", {"blend-mode": "additive"}, ValueError)])
def test_refused(fire, tmp_path, fmt, opts, error):
    dest = tmp_path/("Build/Fire" if fmt in ("elements", "atlas") else "Build/A.png")
    with pytest.raises(error):
        out(fire, fmt, dest, **opts)
    assert not (tmp_path/"Build").exists()


def test_composite_refuses_behavior(fire, tmp_path):
    for opts in ({"behavior": "Burn"}, {"from": "0"}):
        with pytest.raises(Problem) as exc:
            out(fire, "sheet", tmp_path/"Build/A.png", "Mini", **opts)
        assert exc.value.code == "UNSUPPORTED_TARGET"


def test_verify(fire):
    from copy import deepcopy
    from dataclasses import replace

    doc = fire.read("Fire")
    burn, pop = doc.definition["behaviors"]
    assert moments(replay(doc, burn), "standard") == [0, .25, .5, .75, 1]
    assert moments(replay(doc, pop), "detailed") == sorted({i/10 for i in range(11)} | {.25, .75})
    assert len(moments(replay(doc, burn), "all-frames")) == 61
    for mode in ("standard", "detailed", "all-frames"):
        assert amount(doc, mode) == len(list(views(doc, mode)))
    other = replace(doc, definition=deepcopy(doc.definition))
    other.definition["behaviors"][1]["emitters"][0]["initial"]["speed"] = dict(min=60, max=60)
    with pytest.raises(Problem) as exc:
        verify([(doc, other)], "standard", {}, lambda *args: None, [])
    assert exc.value.code == "IMAGE_DIFFERENCE"
    assert (exc.value.value["behavior"], exc.value.value["time"]) == ("Pop", .25)
