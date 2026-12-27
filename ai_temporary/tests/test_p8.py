"""P8b 粒子の乱数・発生・運動・寿命変化。期待値は仕様書第 3 節の検算表と逐次計算。"""

from copy import deepcopy
from dataclasses import replace
import math
from pathlib import Path

import numpy as np
import pytest

from sprite_master.adapters.json_io import parse_json
from sprite_master.adapters.workspace import checked
from sprite_master.core import particles
from sprite_master.core.colors import rgba
from sprite_master.core.model import Problem, Snapshot
from sprite_master.core.motion import FIELDS, sample
from sprite_master.core.particles import Player, estimate, validate

CAMPFIRE = Path(__file__).parents[2]/"documents/records/Drafts/Campfire.json"
FLICKER = dict(type="Animation", formatVersion=2, tracks=[dict(elementId="Flame", image=[
    dict(frame=0, value="Flame1"), dict(frame=6, value="Flame2")])], durationFrames=12)


def campfire():
    images = {n: np.full((16, 16, 4), 255, np.uint8) for n in ("Flame1", "Flame2")}
    images["Spark"] = np.full((8, 8, 4), 255, np.uint8)
    return Snapshot("Campfire", checked(CAMPFIRE.read_bytes(), "Particle"), images, {}, {}, "",
                    {"Flicker": deepcopy(FLICKER)}).check()


def build(change=None, animation=None, **behavior):
    """Pop の Spark だけを持ち、指定項目を差し替えた定義を作る。"""
    doc = campfire()
    data = deepcopy(doc.definition)
    pop = data["behaviors"][1] | behavior
    emitter = pop["emitters"][0]
    emitter["forces"]["gravity"] = dict(x=0, y=0)
    emitter["forces"]["drag"] = dict(min=0, max=0)
    for path, value in (change or {}).items():
        *parents, last = path.split(".")
        item = emitter
        for p in parents:
            item = item[p]
        item[last] = dict(min=value, max=value) if isinstance(item.get(last), dict) and "min" in item[last] \
            and not isinstance(value, dict) else value
    data["behaviors"] = [pop]
    motions = {"Move": dict(type="Animation", formatVersion=2, tracks=[dict(animation, elementId="Spark")],
                            durationFrames=60)} if animation else {}
    return replace(doc, definition=data, animations=motions)


def test_random_table():
    assert particles.fnv("Spark") == 0xCB9DDE0A
    for seed, cycle, index, channel, expected in (
            (12345, 0, 0, 0, 0x9575ACE3), (12345, 0, 0, 1, 0x09369342), (12345, 0, 1, 0, 0x557E8462),
            (12345, 1, 0, 0, 0xC0799AF2), (0, 0, 0, 0, 0xDCF52322)):
        base = particles.stream(seed, "Spark")
        value = particles.draws(base, np.array([cycle]), np.array([index]), channel)
        assert value.dtype == np.uint32 and int(value[0]) == expected


@pytest.mark.parametrize("place,velocity,gravity,drag,tangential,ticks,expected", [
    ((0, 0), (0, 100), (0, -100), 0, 0, 60, (0, 50)),
    ((0, 0), (0, 100), (0, -100), 0, 0, 30.5, (0, 37.909722)),
    ((0, 0), (100, 0), (0, 0), 2, 0, 60, (43.237239, 0)),
    ((0, 0), (60, 80), (0, -120), 1, 0, 30, (23.608707, 18.801915)),
    ((10, 0), (0, 0), (0, 0), 0, 20, 60, (8.491556, 9.722979)),
])
def test_motion_table(place, velocity, gravity, drag, tangential, ticks, expected):
    p, _ = particles.travel(np.array([place], float), np.array([velocity], float), np.array(gravity, float),
                            np.array([drag], float), np.zeros(1), np.array([tangential], float), np.array([ticks/60]))
    assert p[0] == pytest.approx(expected, abs=1e-6)


def slow(p, v, g, drag, radial, tangential, age):
    """仕様書の式をそのまま 1 粒子ずつ計算する。"""
    dt = 1/60

    def step(p, v):
        r = math.hypot(*p)
        x, y = (p[0]/r, p[1]/r) if r >= 1e-6 else (0, 0)
        a = (g[0]+radial*x-tangential*y, g[1]+radial*y+tangential*x)
        w = [(v[i]+a[i]*dt)*math.exp(-drag*dt) for i in (0, 1)]
        return [p[i]+(v[i]+w[i])*dt/2 for i in (0, 1)], w

    whole = math.floor(age*60)
    for _ in range(whole):
        p, v = step(p, v)
    q, w = step(p, v)
    f = age*60-whole
    return [a+(b-a)*f for a, b in zip([*p, *v], [*q, *w])]


@pytest.mark.parametrize("swirl,drag", [(0, 0), (0, 1), (1, 0), (1, 1)])
def test_travel_matches_reference(swirl, drag):
    rng = np.random.default_rng(1)
    n = 40
    place, velocity = rng.uniform(-20, 20, (n, 2)), rng.uniform(-90, 90, (n, 2))
    place[0] = 0
    drags, radial, tangential = (rng.uniform(0, 3, n)*drag, rng.uniform(-50, 50, n)*swirl, rng.uniform(-50, 50, n)*swirl)
    age = rng.uniform(0, 2, n)
    age[:2] = 0, .5
    p, v = particles.travel(place, velocity, np.array([5., -90]), drags, radial, tangential, age)
    expected = [slow(*a) for a in zip(place, velocity, [(5., -90)]*n, drags, radial, tangential, age)]
    assert np.allclose(np.hstack([p, v]), expected, rtol=0, atol=1e-6)


def births(doc, time, **options):
    cloud, = Player(doc, **options).clouds(time)
    return cloud


def test_continuous_and_burst():
    doc = build({"emission": dict(startTime=.1, endTime=.4, rate=10, bursts=[dict(time=.2, count=2)]),
                 "initial.lifetime": 5})
    cloud = births(doc, .5)
    # 0.3 秒 × 毎秒 10 個は、丸め誤差があっても 3 個。終了時刻には発生しない。
    assert cloud.birth == pytest.approx([.1, .2, .2, .2, .3])
    assert sorted(cloud.index.tolist()) == [0, 1, 2, 3, 4]
    assert len(births(doc, .05).birth) == 0
    half = build({"emission": dict(startTime=0, endTime=.25, rate=10, bursts=[]), "initial.lifetime": 5})
    assert len(births(half, .3).birth) == 3
    null = build({"emission": dict(startTime=0, endTime=None, rate=10, bursts=[]), "initial.lifetime": 5})
    assert len(births(null, 4).birth) == 5


def test_lifetime_and_cycle():
    doc = build({"initial.lifetime": .5, "emission": dict(startTime=0, endTime=0, rate=0, bursts=[dict(time=0, count=1)])},
                duration=.25, loop=True)
    assert births(doc, 0).age.tolist() == [0]
    cloud = births(doc, .5)
    assert cloud.cycle.tolist() == [1, 2] and cloud.age.tolist() == [.25, 0]
    once = replace(doc, definition=dict(doc.definition, behaviors=[dict(doc.definition["behaviors"][0], loop=False)]))
    player = Player(once)
    assert len(player.clouds(.499)[0].age) == 1 and len(player.clouds(.5)[0].age) == 0
    assert player.finish() == .5 and Player(doc).finish() is None
    assert len(Player(once, loop=True).clouds(.5)[0].age) == 2


def test_cycles_differ_and_warmup():
    doc = build({"initial.lifetime": 1}, loop=True)
    cloud = births(doc, .75)
    a, b = (cloud.velocity[cloud.cycle == c] for c in (0, 1))
    assert len(a) == len(b) == 32 and not np.allclose(a, b)
    warm = replace(doc, definition=dict(doc.definition, behaviors=[dict(doc.definition["behaviors"][0], warmupTime=.5)]))
    assert np.array_equal(births(warm, .25).position, cloud.position)


def test_shapes():
    count = 20000
    burst = dict(startTime=0, endTime=0, rate=0, bursts=[dict(time=0, count=count)])
    base = {"emission": burst, "initial.speed": 10}
    wide = dict(limits=dict(maxParticles=count))

    def cloud(extra):
        return births(replace(build(base | extra), project=wide), 0)

    c = cloud({"shape": dict(type="Circle", innerRadius=5, radius=10), "offset": dict(x=3, y=-2)})
    r = np.hypot(*(c.position-[3, -2]).T)
    assert 5 <= r.min() and r.max() <= 10
    # 面積に対して均等なら、面積を等分する半径の内側に半数が入る。
    assert np.mean(r < math.sqrt((25+100)/2)) == pytest.approx(.5, abs=.02)
    unit = (c.position-[3, -2])/r[:, None]
    assert np.allclose(c.velocity, unit*10)
    c = cloud({"shape": dict(type="Rectangle", width=20, height=4)})
    assert (np.abs(c.position) <= [10, 2]).all()
    assert np.abs(c.position).mean(axis=0) == pytest.approx([5, 1], rel=.03)
    c = cloud({"initial.directionMode": "Fixed", "initial.direction": 90, "initial.spread": 10})
    angle = np.degrees(np.arctan2(c.velocity[:, 1], c.velocity[:, 0]))
    assert 80 <= angle.min() < 80.1 and 99.9 < angle.max() <= 100
    angle = np.degrees(np.arctan2(*cloud({}).velocity.T[::-1])) % 360
    assert np.histogram(angle, 4, (0, 360))[0] == pytest.approx([count/4]*4, rel=.05)


def test_direct_and_order_independent():
    player = Player(campfire(), "Burn", seed=7)
    player.clouds(.3)
    direct = Player(campfire(), "Burn", seed=7).clouds(1.234)[0]
    after = player.clouds(1.234)[0]
    for name in ("cycle", "index", "age", "position", "velocity", "rotation", "scale", "color", "frame"):
        assert np.array_equal(getattr(direct, name), getattr(after, name)), name
    # エミッターの追加と並べ替えでは、残りの動きは変わらない。
    doc = campfire()
    data = deepcopy(doc.definition)
    other = deepcopy(data["behaviors"][1]["emitters"][0])
    data["behaviors"][0]["emitters"].insert(0, other)
    moved = Player(replace(doc, definition=data), "Burn", seed=7).clouds(1.234)[1]
    assert np.array_equal(direct.position, moved.position)
    assert (np.diff(direct.birth) >= 0).all()


def test_over_life_and_orientation():
    doc = build({"initial.lifetime": 1, "initial.color": dict(min="#FF804020", max="#FF804020"), "initial.scale": 2,
                 "scaleOverLife": [dict(time=.5, value=3), dict(time=1, value=0, ease="Step")],
                 "colorOverLife": [dict(time=1, value="#00FFFFFF", ease="InQuad")],
                 "initial.directionMode": "Fixed", "initial.direction": 30, "initial.angularVelocity": 10,
                 "orientation": "Velocity"})
    c = births(doc, .25)
    assert c.scale == pytest.approx([4]*32)
    assert c.color[0] == pytest.approx([128/255, 64/255, 32/255, 1-.0625])
    assert c.rotation == pytest.approx([32.5]*32)
    assert births(doc, .75).scale == pytest.approx([6]*32)
    still = build({"initial.speed": 0, "initial.directionMode": "Fixed", "initial.direction": 70,
                   "orientation": "Velocity"})
    assert births(still, .1).rotation == pytest.approx([70]*32)


ROW = dict(
    position=[dict(frame=10, x=4, y=8, ease="OutBack"), dict(frame=40, x=-2, y=0, ease="InOutSine")],
    rotation=[dict(frame=0, value=10), dict(frame=20, value=300), dict(frame=50, value=0, direction=-1, ease="OutQuad")],
    scale=[dict(frame=30, value=0, ease="OutElastic"), dict(frame=45, value=2)],
    color=[dict(frame=15, value="#80204060", ease="InCubic")],
    size=[dict(frame=0, width=8, height=4), dict(frame=30, width=16, height=2, ease="Linear")],
    image=[dict(frame=12, value="Flame1")], visible=[dict(frame=5, value=False), dict(frame=25, value=True)],
    flipX=[dict(frame=33, value=True)])


def test_part_matches_motion():
    doc = build(animation=ROW)
    frames = np.linspace(0, 60, 121)
    result = particles.part(doc.nodes["Spark"], doc.animations["Move"]["tracks"][0], frames)
    base = dict(doc.nodes["Spark"], position=dict(x=0, y=0), visible=True)
    for i, t in enumerate(frames):
        e = base | {p: sample(p, ROW[p], base[p], t, p == "color") for p in FIELDS if p in ROW}
        color = e["color"] if isinstance(e["color"], tuple) else rgba(e["color"])/255
        actual = [*result.position[i], result.rotation[i], result.scale[i], *result.color[i], *result.size[i]]
        assert actual == pytest.approx([e["position"]["x"], e["position"]["y"], e["rotation"], e["scale"], *color,
                                        e["size"]["width"], e["size"]["height"]], abs=1e-9), t
        assert (result.names[result.image[i]], *result.flip[i], result.visible[i]) == (
            e["image"], e["flipX"], e["flipY"], e["visible"])
    # 回転の最初のキーが 0 より後でも、到着側の方向を使う。
    late = [dict(frame=10, value=90, direction=-1), dict(frame=20, value=90)]
    result = particles.part(doc.nodes["Spark"], dict(rotation=late), np.array([5., 15]))
    assert result.rotation == pytest.approx([sample("rotation", late, 0, t) for t in (5, 15)])


@pytest.mark.parametrize("mode,speed,age,expected", [
    ("Once", 2, .25, 30), ("Once", 2, .9, 60), ("Loop", 1, 1.5, 30), ("FitLifetime", 1, .5, 15)])
def test_animation_time(mode, speed, age, expected):
    doc = build({"initial.lifetime": 2, "animation": dict(name="Move", mode=mode, speed=speed, randomStart=False)}, ROW)
    validate(doc)
    assert births(doc, age).frame == pytest.approx([expected]*32)


def test_random_start():
    doc = build({"initial.lifetime": 2, "animation": dict(name="Move", mode="Loop", speed=1, randomStart=True)}, ROW)
    frame = births(doc, .5).frame
    assert 0 <= frame.min() < 15 and 45 < frame.max() < 60 and len(set(frame)) == 32


def test_estimate():
    doc = campfire()
    assert [estimate(b) for b in doc.definition["behaviors"]] == [24, 32]
    # ループの重なりは寿命を超えた周期で最大になる。
    doc = build({"initial.lifetime": 1.2, "emission": dict(startTime=0, endTime=0, rate=0, bursts=[dict(time=.1, count=3)])})
    pop = doc.definition["behaviors"][0]
    assert estimate(pop) == 3 and estimate(pop, True) == 9
    two = deepcopy(pop)
    two["duration"] = 10
    two["emitters"].append(deepcopy(two["emitters"][0]))
    two["emitters"][1]["emission"]["bursts"][0]["time"] = 5
    assert estimate(two) == 3
    huge = build({"emission": dict(startTime=0, endTime=None, rate=1e300, bursts=[])})
    with pytest.raises(Problem, match="上限"):
        validate(huge)
    with pytest.raises(Problem, match="上限"):
        Player(huge)
    dense = build({"emission": dict(startTime=0, endTime=None, rate=10000, bursts=[]), "initial.lifetime": 1}, duration=2)
    assert estimate(dense.definition["behaviors"][0]) == 10000
    validate(dense)


def test_estimate_bounds_playback():
    player = Player(campfire(), "Burn", seed=3)
    assert max(len(player.clouds(t)[0].age) for t in np.random.default_rng(2).uniform(0, 6, 300)) <= player.estimate


def test_seed():
    doc = campfire()
    assert Player(doc, "Pop").seed == 12345 and Player(doc, "Pop", seed=3).seed == 3
    values = {Player(doc).seed for _ in range(20)}
    assert all(0 <= v <= 0x7FFFFFFF for v in values) and len(values) > 1
    for bad in (-1, 1 << 31, 1.5, True):
        with pytest.raises(Problem):
            Player(doc, seed=bad)
    with pytest.raises(Problem, match="None|Other"):
        Player(doc, "Other")


def test_validate_campfire():
    assert validate(campfire()) == []


@pytest.mark.parametrize("change,code", [
    ({"elementId": "Lost"}, "ELEMENT_NOT_FOUND"),
    ({"animation": dict(name="Lost", mode="Once", speed=1, randomStart=False)}, "ANIMATION_NOT_FOUND"),
    ({"animation": dict(name="Move", mode="FitLifetime", speed=2, randomStart=False)}, "INVALID_ANIMATION"),
    ({"animation": dict(name="Move", mode="Once", speed=1, randomStart=True)}, "INVALID_ANIMATION"),
    ({"initial.speed": dict(min=2, max=1)}, "INVALID_RANGE"),
    ({"forces.drag": dict(min=2, max=1)}, "INVALID_RANGE"),
    ({"shape": dict(type="Circle", innerRadius=2, radius=1)}, "INVALID_RANGE"),
    ({"emission.startTime": .2}, "INVALID_TIME"), ({"emission.endTime": .6}, "INVALID_TIME"),
    ({"emission.bursts": [dict(time=.5, count=1)]}, "INVALID_TIME"),
    ({"scaleOverLife": [dict(time=.5, value=1), dict(time=.5, value=2)]}, "INVALID_KEY_ORDER"),
    ({"emission.bursts": [dict(time=0, count=10001)]}, "LIMIT_EXCEEDED"),
])
def test_validate_errors(change, code):
    with pytest.raises(Problem) as exc:
        validate(build(change, ROW))
    assert exc.value.code == code


def test_validate_references():
    doc = build(animation=ROW)
    codes = [c for c, _ in validate(doc)]
    assert codes.count("UNUSED_ANIMATION") == 1 and "UNUSED_ELEMENT" in codes
    move = doc.animations["Move"]
    for bad in (dict(move, events=[dict(frame=0, name="x", value="")]), dict(move, tracks=move["tracks"]*2),
                dict(move, tracks=[dict(elementId="Spark", priority=[dict(frame=0, value=1)])])):
        with pytest.raises(Problem, match="トラック"):
            validate(replace(doc, animations=dict(Move=bad)))
    wrong = build({"animation": dict(name="Move", mode="Once", speed=1, randomStart=False)}, ROW)
    wrong.animations["Move"]["tracks"][0]["elementId"] = "Flame"
    with pytest.raises(Problem, match="対象"):
        validate(wrong)
    data = deepcopy(campfire().definition)
    data["behaviors"].append(dict(data["behaviors"][0], id="burn"))
    with pytest.raises(Problem, match="burn"):
        validate(replace(campfire(), definition=data))
    empty = replace(campfire(), definition=dict(campfire().definition, behaviors=[]))
    assert validate(empty)[0][0] == "NO_BEHAVIOR"


def test_example_is_registered():
    assert parse_json(CAMPFIRE.read_bytes())["type"] == "Particle"
