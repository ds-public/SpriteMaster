"""P8c 粒子の描画。同じ配置を複合スプライトで組んだ既存描画と、手計算した画素を期待値とする。"""

from copy import deepcopy
from dataclasses import replace
from math import floor
import tracemalloc

import numpy as np
import pytest

from sprite_master.core import particle_scene, rendering
from sprite_master.core.model import Problem, Snapshot
from sprite_master.core.particle_scene import ParticleScene
from sprite_master.core.particles import Player
from sprite_master.core.rendering import BUDGET, draw, visible
from sprite_master.core.scene import Scene
from test_p8 import ROW, build

SIZE = 120, 90


def textured(doc):
    """絵ごとに寸法・色・透明度が異なる画像へ置き換える。"""
    rng = np.random.default_rng(4)
    images = {n: rng.integers(0, 256, (h, w, 4), np.uint8) for n, h, w in (
        ("Flame1", 16, 16), ("Flame2", 8, 24), ("Spark", 8, 8))}
    images["Spark"][2:4, 1:6, 3] = 0
    return replace(doc, images=images)


def crowd(count=60, **change):
    base = {"emission": dict(startTime=0, endTime=0, rate=0, bursts=[dict(time=0, count=count)]),
            "shape": dict(type="Rectangle", width=130, height=100), "initial.lifetime": 5,
            "initial.rotation": dict(min=-180, max=180), "initial.scale": dict(min=.3, max=2),
            "initial.color": dict(min="#40FF4080", max="#FF80FFFF"),
            "forces.tangentialAcceleration": dict(min=-30, max=30),
            "animation": dict(name="Move", mode="Loop", speed=1, randomStart=True)}
    doc = textured(build(base | change, ROW))
    spark = dict(doc.nodes["Spark"], pivot=dict(x=.25, y=-.5), rotation=15, flipY=True)
    return replace(doc, definition=dict(doc.definition, elements=[doc.elements[0], spark]))


def composite(scene, origin):
    """粒子 1 個を、画像なしの親とパーツの組に置き換える。"""
    elements, tints = [], {}
    for n, cloud in enumerate(scene.clouds):
        e = scene.doc.nodes[cloud.emitter["elementId"]]
        for i in range(len(cloud.age)):
            key, p = f"P{n}-{i}", cloud.part
            base = dict(parentId=None, image=None, size=dict(width=0, height=0), anchor=dict(x=0, y=0),
                        pivot=dict(x=0, y=0), color="#FFFFFFFF", visible=True, flipX=False, flipY=False, priority=0)
            elements.append(dict(base, id=key, position=dict(zip("xy", np.add(origin, cloud.position[i]))),
                                 rotation=cloud.rotation[i], scale=cloud.scale[i]))
            elements.append(dict(base, id=key+"i", parentId=key, image=p.names[p.image[i]], pivot=e["pivot"],
                                 size=dict(width=p.size[i, 0], height=p.size[i, 1]),
                                 position=dict(zip("xy", p.position[i])), rotation=p.rotation[i], scale=p.scale[i],
                                 flipX=p.flip[i, 0], flipY=p.flip[i, 1], visible=bool(p.visible[i])))
            tints[key+"i"] = tuple(cloud.color[i]*p.color[i])
    return Snapshot("Same", dict(elements=elements), scene.doc.images, {}, {}, "", tints=tints)


@pytest.mark.parametrize("linear", [False, True])
@pytest.mark.parametrize("scale,snap,origin", [(1, True, None), (2.5, False, (31.5, 40)), (.5, True, (0, 0))])
def test_matches_composite(linear, scale, snap, origin):
    doc = crowd()
    scene = ParticleScene(Player(doc), .7, *SIZE, scale, snap, origin)
    same = Scene(composite(scene, origin or (60, 45)), *SIZE, scale, snap)
    assert len(scene.boxes) == len(same.items) > 30
    assert scene.geometry == same.geometry
    rng = np.random.default_rng(5)
    h, w = scene.screen[3], scene.screen[2]
    picture = rng.integers(0, 256, (h, w, 4), np.uint8)
    for options in ({}, dict(opacity=.4, factor=.3, blend=(10, 200, 90)), dict(background=(20, 60, 99, 255)),
                    dict(background=(20, 60, 99, 100)), dict(background="checker"), dict(background=picture),
                    dict(additive=True), dict(additive=True, background="checker", opacity=.7)):
        a, b = (draw(s, linear=linear, **options) for s in (scene, same))
        assert a.any() and np.array_equal(a, b), options
    assert visible(scene, linear=linear) == visible(same, linear=linear)
    box = (-15, 7, 60, 41)
    assert np.array_equal(draw(scene, box, linear=linear), draw(same, box, linear=linear))


@pytest.mark.parametrize("strip,chunk", [(1, 50), (7, 300), (128, 1), (4096, 1 << 18)])
def test_splitting_does_not_change_pixels(monkeypatch, strip, chunk):
    doc = crowd(200)
    data = deepcopy(doc.definition)
    emitters = data["behaviors"][0]["emitters"]
    emitters.append(dict(deepcopy(emitters[0]), id="Smoke", blendMode="Alpha"))
    scene = ParticleScene(Player(replace(doc, definition=data)), .7, *SIZE)
    assert 0 < scene.additive.sum() < len(scene.additive)
    for options in ({}, dict(additive=None, background="checker")):
        expected = draw(scene, **options)
        with monkeypatch.context() as m:
            m.setattr(rendering, "STRIP", strip)
            for module in (rendering, particle_scene):
                m.setattr(module, "CHUNK", chunk)
            assert np.array_equal(draw(scene, **options), expected)


def layers(*specs):
    """画面全体を覆う単色の粒子を、エミッター順に 1 個ずつ重ねる。"""
    doc = build({"initial.speed": 0, "initial.lifetime": 1,
                 "emission": dict(startTime=0, endTime=0, rate=0, bursts=[dict(time=0, count=1)]), "colorOverLife": [],
                 "orientation": "Free"})
    data = deepcopy(doc.definition)
    first, = data["behaviors"][0]["emitters"]
    data["behaviors"][0]["emitters"] = [
        dict(deepcopy(first), id=f"E{i}", blendMode=mode, initial=dict(first["initial"], color=dict(min=c, max=c)))
        for i, (mode, c) in enumerate(specs)]
    return ParticleScene(Player(replace(doc, definition=data)), 0, 8, 8)


def test_mixed_by_hand():
    # 黒背景に通常の赤（A=128/255）、その上に加算の緑（A=128/255）、最後に通常の青（A=51/255）。
    scene = layers(("Alpha", "#80FF0000"), ("Additive", "#8000FF00"), ("Alpha", "#330000FF"))
    pixel = draw(scene, additive=None)[0, 0]
    half, rest = 128/255, 1-51/255
    assert pixel.tolist() == [floor(v*255+.5) for v in (half*rest, half*rest, 51/255)]+[255]
    # 逆順では青の減衰を受けない。
    pixel = draw(layers(("Alpha", "#330000FF"), ("Additive", "#8000FF00")), additive=None)[0, 0]
    assert pixel.tolist() == [0, 128, 51, 255]
    # 加算は背景の RGB を減らさず、アルファも変えない。
    pixel = draw(layers(("Additive", "#8000FF00")), additive=None, background=(40, 100, 60, 255))[0, 0]
    assert pixel.tolist() == [40, 228, 60, 255]
    # 透明背景への出力は、全粒子を通常合成とする。
    pixel = draw(layers(("Additive", "#8000FF00")))[0, 0]
    assert pixel.tolist() == [0, 255, 0, 128]


def test_front_is_later():
    scene = layers(("Alpha", "#FFFF0000"), ("Alpha", "#FF00FF00"))
    assert draw(scene)[0, 0].tolist() == [0, 255, 0, 255]


def test_background_and_empty():
    scene = layers(("Additive", "#8000FF00"))
    for background in ((0, 0, 0, 0), (0, 0, 0, 128)):
        with pytest.raises(Problem, match="不透明"):
            draw(scene, additive=None, background=background)
    gone = ParticleScene(Player(scene.doc), 1.5, 8, 8)
    assert gone.geometry is None and visible(gone) is None
    # 粒子が消えた瞬間も加算用の黒背景を維持する。
    assert draw(gone, additive=None)[0, 0].tolist() == [0, 0, 0, 255]
    assert not draw(gone).any()


def test_emitter_filter():
    scene = layers(("Alpha", "#FFFF0000"), ("Alpha", "#FF00FF00"))
    only = ParticleScene(Player(scene.doc), 0, 8, 8, emitters={"E0"})
    assert draw(only)[0, 0].tolist() == [255, 0, 0, 255]


def test_numeric_limit():
    doc = crowd(**{"initial.speed": 1e300, "forces.drag": 0, "forces.tangentialAcceleration": 1e300})
    with pytest.raises(Problem) as exc:
        ParticleScene(Player(doc), 1, *SIZE)
    assert exc.value.code == "TRANSFORM_ERROR"


def test_work_memory():
    doc = crowd(300, **{"initial.scale": 60})
    scene = ParticleScene(Player(doc), .7, 1920, 1080)
    tracemalloc.start()
    try:
        out = draw(scene, linear=True, additive=None)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    print("peak", peak)
    assert peak-out.nbytes <= BUDGET
