"""パーティクル仕様書第 3 節だけから書いた、確認用の独立した計算。

SpriteMaster 本体を使わず、1 粒子ずつ標準ライブラリだけで計算する。遅いが、他言語へ移植するときの手本になる。
python ai_temporary/tests/Reference/Particles/reference.py で Expected.json を作り直す。
採用済みの期待値を変えるときは、テスト計画第 8 節の承認を得る。
"""

import json
import math
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
MASK = 0xFFFFFFFF
# (挙動, seed, ループの上書き, 時刻)
CASES = [("Shapes", 12345, None, (0, .1, .95)), ("Forces", 2147483647, None, (.0125, .5, 1.3)),
         ("Life", 7, None, (.05, .4, .9)), ("Frames", 99, None, (.1, .45, .8)),
         ("Cycle", 0, None, (0, .65, 7.3)), ("Cycle", 0, False, (0, .3))]


def fmix(h):
    h ^= h >> 16
    h = h*0x85EBCA6B & MASK
    h ^= h >> 13
    h = h*0xC2B2AE35 & MASK
    return h ^ h >> 16


def mix(h, word):
    return fmix((h ^ word & MASK)+0x9E3779B9 & MASK)


def fnv(text):
    h = 0x811C9DC5
    for b in text.encode("utf-8"):
        h = (h ^ b)*0x01000193 & MASK
    return h


def ease(name, t):
    if t <= 0 or t >= 1:
        return float(t >= 1)
    if name in ("Linear", "Step"):
        return t if name == "Linear" else 0.

    def bounce(u):
        k = 121/16
        for limit, center, base in ((4/11, 0, 0), (8/11, 6/11, 3/4), (10/11, 9/11, 15/16), (2, 21/22, 63/64)):
            if u < limit:
                return k*(u-center)**2+base

    kind = next(k for k in ("InOut", "Out", "In") if name.startswith(k))
    formula = {"Sine": lambda x: 1-math.cos(math.pi*x/2), "Quad": lambda x: x**2, "Cubic": lambda x: x**3,
               "Quart": lambda x: x**4, "Quint": lambda x: x**5, "Expo": lambda x: 2**(10*x-10),
               "Circ": lambda x: 1-math.sqrt(max(0, 1-x*x)), "Back": lambda x: 2.70158*x**3-1.70158*x*x,
               "Elastic": lambda x: 2**(10*x-10)*math.cos(20*math.pi*(1-x)/3),
               "Bounce": lambda x: 1-bounce(1-x)}[name[len(kind):]]

    def g(x):
        return float(x) if x in (0, 1) else formula(x)

    if kind == "In":
        return g(t)
    if kind == "Out":
        return 1-g(1-t)
    return g(2*t)/2 if t < .5 else 1-g(2-2*t)/2


def over_life(keys, t, start, read):
    """寿命変化。最初のキーより前は、時刻 0 に start があるものとする。"""
    keys = [(k["time"], read(k["value"]), k.get("ease", "Linear")) for k in keys]
    if not keys or keys[0][0] > 0:
        keys.insert(0, (0, start, "Linear"))
    for (a, low, _), (b, high, name) in zip(keys, keys[1:]):
        if t < b:
            w = ease(name, (t-a)/(b-a))
            return [x+(y-x)*w for x, y in zip(low, high)]
    return keys[-1][1]


def rgba(text):
    """#AARRGGBB と #RRGGBB を RGBA 順の数値にする。6 桁なら A は 255。"""
    digits = text[1:].rjust(8, "F")
    return [int(digits[i:i+2], 16) for i in (2, 4, 6, 0)]


def births(emitter, duration, loop, now):
    """発生済みの粒子を (発生時刻, 周期, 番号) で返す。"""
    e = emitter["emission"]
    end = duration if e["endTime"] is None else e["endTime"]
    steady = max(0, math.ceil((end-e["startTime"])*e["rate"]-1e-9))
    times = [e["startTime"]+k/e["rate"] for k in range(steady)]
    for burst in e["bursts"]:
        times += [burst["time"]]*burst["count"]
    cycles = int(now/duration)+1 if loop else 1
    return [(c*duration+t, c, i) for c in range(cycles) for i, t in enumerate(times) if c*duration+t <= now]


def particle(e, anims, parts, seed, cycle, index, age):
    """経過時間 age の状態。寿命を過ぎていれば None。"""
    base = mix(mix(mix(seed, fnv(e["id"])), cycle), index)

    def u(channel):
        return mix(base, channel)/2**32

    def pick(channel, span):
        return span["min"]+(span["max"]-span["min"])*u(channel)

    start, force, shape = e["initial"], e["forces"], e["shape"]
    life = pick(0, start["lifetime"])
    if age >= life:
        return None
    x = y = 0.
    if shape["type"] == "Circle":
        inner, outer = shape["innerRadius"]**2, shape["radius"]**2
        r, a = math.sqrt(inner+u(1)*(outer-inner)), math.radians(360*u(2))
        x, y = r*math.cos(a), r*math.sin(a)
    elif shape["type"] == "Rectangle":
        x, y = (u(1)-.5)*shape["width"], (u(2)-.5)*shape["height"]
    fan = start["spread"]*(2*u(3)-1)
    if start["directionMode"] == "Fixed":
        heading = start["direction"]+fan
    elif x or y:
        heading = math.degrees(math.atan2(y, x))+fan
    else:
        heading = 360*u(3)
    speed = pick(4, start["speed"])
    vx, vy = speed*math.cos(math.radians(heading)), speed*math.sin(math.radians(heading))
    drag, radial, tangential = (pick(9, force["drag"]), pick(10, force["radialAcceleration"]),
                                pick(11, force["tangentialAcceleration"]))
    dt = 1/60

    def step(x, y, vx, vy):
        r = math.hypot(x, y)
        ux, uy = (x/r, y/r) if r >= .000001 else (0, 0)
        ax = force["gravity"]["x"]+radial*ux-tangential*uy
        ay = force["gravity"]["y"]+radial*uy+tangential*ux
        fade = math.exp(-drag*dt)
        wx, wy = (vx+ax*dt)*fade, (vy+ay*dt)*fade
        return x+(vx+wx)*dt/2, y+(vy+wy)*dt/2, wx, wy

    whole = math.floor(age*60)
    state = x, y, vx, vy
    for _ in range(whole):
        state = step(*state)
    x, y, vx, vy = (a+(b-a)*(age*60-whole) for a, b in zip(state, step(*state)))
    rotation = pick(5, start["rotation"])+pick(6, start["angularVelocity"])*age
    if e["orientation"] == "Velocity":
        rotation += math.degrees(math.atan2(vy, vx)) if vx or vy else heading
    t = age/life
    scale = pick(7, start["scale"])*max(0, over_life(e["scaleOverLife"], t, [1], lambda v: [v])[0])
    tint = over_life(e["colorOverLife"], t, [255]*4, rgba)
    color = [(a+(b-a)*u(8))*min(255, max(0, c))/255
             for a, b, c in zip(rgba(start["color"]["min"]), rgba(start["color"]["max"]), tint)]

    frame, image, visible = None, parts[e["elementId"]]["image"], True
    use = e["animation"]
    if use:
        anim = anims[use["name"]]
        end = anim["durationFrames"]
        frame = age*60*use["speed"]
        if use["mode"] == "FitLifetime":
            frame = t*end
        elif use["mode"] == "Loop" and end:
            frame = (frame+(u(12)*end if use["randomStart"] else 0)) % end
        frame = min(frame, end)
        for row in anim["tracks"]:
            for key in row.get("image", []):
                image = key["value"] if key["frame"] <= frame else image
            for key in row.get("visible", []):
                visible = key["value"] if key["frame"] <= frame else visible
    return dict(emitterId=e["id"], cycle=cycle, index=index, age=age, lifetime=life, position=dict(
        x=x+e["offset"]["x"], y=y+e["offset"]["y"]), velocity=dict(x=vx, y=vy), rotation=rotation, scale=scale,
        color="#"+"".join(f"{math.floor(color[i]+.5):02X}" for i in (3, 0, 1, 2)), image=image, visible=visible,
        animationFrame=frame)


def simulate(definition, anims, name, seed, loop, time):
    """描画順（奥から手前）の全粒子。"""
    behavior = next(b for b in definition["behaviors"] if b["id"] == name)
    parts = {p["id"]: p for p in definition["elements"]}
    loop = behavior["loop"] if loop is None else loop
    now = time+behavior["warmupTime"]
    result = []
    for e in behavior["emitters"]:
        for birth, cycle, index in sorted(births(e, behavior["duration"], loop, now)):
            item = particle(e, anims, parts, seed, cycle, index, now-birth)
            if item:
                result.append(item)
    return result


def load(folder):
    read = json.loads
    anims = {p.stem: read(p.read_text("utf-8")) for p in (folder/"Animations").glob("*.json")}
    return read((folder/(folder.name+".json")).read_text("utf-8")), anims


def expected():
    definition, anims = load(FOLDER/"Check")
    cases = []
    for name, seed, loop, times in CASES:
        for time in times:
            case = dict(behavior=name, seed=seed)
            if loop is not None:
                case["loop"] = loop
            cases.append(case | dict(time=time, particles=simulate(definition, anims, name, seed, loop, time)))
    return dict(tolerance=dict(position=.001, velocity=.001, rotation=.001, scale=.00001), cases=cases)


def tidy(value):
    """比較の許容差より十分細かい小数第 9 位で丸めて保存する。"""
    if isinstance(value, float):
        return round(value, 9)+0.
    if isinstance(value, dict):
        return {k: tidy(v) for k, v in value.items()}
    return [tidy(v) for v in value] if isinstance(value, (list, tuple)) else value


if __name__ == "__main__":
    data = tidy(expected())
    (FOLDER/"Expected.json").write_text(json.dumps(data, ensure_ascii=False, indent="\t")+"\n", "utf-8", newline="\n")
    print(len(data["cases"]), [len(c["particles"]) for c in data["cases"]])
