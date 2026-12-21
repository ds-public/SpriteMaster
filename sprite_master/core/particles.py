"""粒子の乱数・発生・運動。時刻を直接指定でき、再生の進行状態を持たない。"""

from dataclasses import dataclass, replace
from math import ceil, floor
from time import time_ns

import numpy as np

from .colors import VERSION, rgba
from .model import Problem
from .motion import arc, duration, ease, used

FPS = 60
# 乱数の用途番号。保存データの再現性に関わるため変更しない。
(LIFETIME, PLACE_A, PLACE_B, DIRECTION, SPEED, ROTATION, SPIN, SCALE,
 COLOR, DRAG, RADIAL, TANGENTIAL, START) = range(13)
# 見積もりで全発生時刻を調べる上限。超える場合は安全側の概算を使う。
EXACT = 1_000_000


def fmix(h):
    h = h ^ (h >> np.uint32(16))
    h = h * np.uint32(0x85EBCA6B)
    h = h ^ (h >> np.uint32(13))
    h = h * np.uint32(0xC2B2AE35)
    return h ^ (h >> np.uint32(16))


def mix(h, word):
    return fmix((h ^ np.asarray(word & 0xFFFFFFFF).astype(np.uint32)) + np.uint32(0x9E3779B9))


def fnv(text):
    h = 0x811C9DC5
    for b in text.encode():
        h = (h ^ b)*0x01000193 & 0xFFFFFFFF
    return h


def stream(seed, emitter_id):
    """要素数 1 の配列で保持し、桁あふれを警告なしで切り捨てる。"""
    return mix(np.array([seed], np.uint32), fnv(emitter_id))


def draws(base, cycle, index, channel):
    return mix(mix(mix(base, cycle), index), channel)


def curve(t, times, values, eases, initial, deltas=None):
    """motion.sample と同じ規則を、時刻の配列にまとめて適用する。"""
    times = np.asarray(times, float)
    values = np.asarray(values, float).reshape(len(times), -1)
    if times[0] > 0:
        times = np.insert(times, 0, 0.)
        values = np.insert(values, 0, initial, axis=0)
        eases = ["Linear", *eases]
    steps = np.diff(values, axis=0) if deltas is None else deltas(values)
    at = np.searchsorted(times, t, side="right")-1
    result = values[at]
    for i in np.unique(at):
        if i == len(times)-1:
            continue
        rows = np.flatnonzero(at == i)
        x = (t[rows]-times[i])/(times[i+1]-times[i])
        if eases[i+1] != "Linear":
            x = np.array([ease(eases[i+1], v) for v in x.tolist()])
        result[rows] += steps[i]*x[:, None]
    return result


def over_life(keys, t, color=False):
    size = 4 if color else 1
    if not keys:
        return np.ones((len(t), size))
    values = [rgba(k["value"]) if color else k["value"] for k in keys]
    result = curve(t, [k["time"] for k in keys], values,
                   [k.get("ease", "Linear") for k in keys], 255. if color else 1.)
    return result.clip(0, 255)/255 if color else result.clip(0)


@dataclass
class Part:
    """粒子ごとのパーツ姿勢。画像は names の添字で持つ。"""
    position: np.ndarray
    rotation: np.ndarray
    scale: np.ndarray
    color: np.ndarray
    size: np.ndarray
    flip: np.ndarray
    visible: np.ndarray
    image: np.ndarray
    names: list


def part(element, row, frames):
    n = len(frames)

    def number(prop, fields=None):
        initial = element.get(prop, dict(x=0, y=0))
        keys = row.get(prop)

        def vector(item):
            if fields:
                return [item[f] for f in fields]
            v = item["value"] if isinstance(item, dict) else item
            return rgba(v) if prop == "color" else [v]

        start = np.asarray(vector(initial), float)
        if not keys:
            return np.broadcast_to(start, (n, len(start))).copy()

        def turn(values):
            # 初期値を先頭に補った場合だけ、最初のキーにも到着方向がある。
            signs = [k.get("direction", 0) for k in keys][len(keys)+1-len(values):]
            return [np.array([arc(float(b-a), s)]) for a, b, s in zip(values[:, 0], values[1:, 0], signs)]

        return curve(frames, [k["frame"] for k in keys], [vector(k) for k in keys],
                     [k.get("ease", "Step" if prop == "size" else "Linear") for k in keys],
                     start, turn if prop == "rotation" else None)

    def switch(prop):
        keys = row.get(prop, [])
        choices = [element.get(prop, True), *(k["value"] for k in keys)]
        return choices, np.searchsorted([k["frame"] for k in keys], frames, side="right")

    def flag(prop):
        choices, at = switch(prop)
        return np.array(choices, bool)[at]

    names, image = switch("image")
    return Part(number("position", "xy"), number("rotation")[:, 0], number("scale")[:, 0].clip(0),
                number("color").clip(0, 255)/255, number("size", ("width", "height")).clip(0),
                np.stack([flag("flipX"), flag("flipY")], axis=1), flag("visible"), image, names)


@dataclass
class Cloud:
    """1 エミッターの生存中の粒子。描画順に並び、位置は発生原点からの相対値。"""
    emitter: dict
    cycle: np.ndarray
    index: np.ndarray
    birth: np.ndarray
    age: np.ndarray
    lifetime: np.ndarray
    position: np.ndarray
    velocity: np.ndarray
    rotation: np.ndarray
    scale: np.ndarray
    color: np.ndarray
    frame: np.ndarray
    part: Part


class Schedule:
    """1 周期内の発生時刻。"""

    def __init__(self, emitter, span, loop):
        e = emitter["emission"]
        self.span, self.loop = span, loop
        self.start, self.rate = e["startTime"], e["rate"]
        end = span if e["endTime"] is None else e["endTime"]
        self.steady = max(0, ceil(min((end-self.start)*self.rate, 1e15)-1e-9))
        self.bursts = e["bursts"]
        self.count = self.steady+sum(b["count"] for b in self.bursts)
        self.life = emitter["initial"]["lifetime"]["max"]
        self.last = max([self.start+(self.steady-1)/self.rate if self.steady else 0.,
                         *(b["time"] for b in self.bursts)])

    def offsets(self):
        return np.concatenate([self.start+np.arange(self.steady)/(self.rate or 1),
                               *(np.full(b["count"], float(b["time"])) for b in self.bursts)])

    def between(self, low, high):
        """low より後、high 以前に発生する粒子の周期・番号・発生時刻。"""
        if not self.count or high < 0:
            return np.empty(0, np.int64), np.empty(0, np.int64), np.empty(0)
        cycles = range(1)
        if self.loop:
            cycles = range(max(0, floor((low-self.last)/self.span)), floor(high/self.span)+1)
        cycle, index, birth = [], [], []

        def add(c, numbers, times):
            times = c*self.span+times
            keep = (times > low) & (times <= high)
            cycle.append(np.full(keep.sum(), c, np.int64))
            index.append(numbers[keep])
            birth.append(times[keep])

        for c in cycles:
            base = c*self.span
            if self.steady:
                # 丸め誤差の分だけ広く候補を取り、発生時刻で選び直す。
                a = max(0, floor(max((low-base-self.start)*self.rate, -1))-1)
                b = min(self.steady, floor(min((high-base-self.start)*self.rate, 1e15))+2)
                if a < b:
                    numbers = np.arange(a, b)
                    add(c, numbers, self.start+numbers/self.rate)
            first = self.steady
            for item in self.bursts:
                if low < base+item["time"] <= high:
                    add(c, np.arange(first, first+item["count"]), np.full(item["count"], float(item["time"])))
                first += item["count"]
        if not birth:
            return self.between(0, -1)
        return np.concatenate(cycle), np.concatenate(index), np.concatenate(birth)


def schedules(behavior, loop=None):
    loop = behavior["loop"] if loop is None else loop
    return [Schedule(e, behavior["duration"], loop) for e in behavior["emitters"]]


def estimate(behavior, loop=None):
    """寿命をすべて最大値とした場合の最大同時数。"""
    plans = [p for p in schedules(behavior, loop) if p.count]
    if not plans:
        return 0
    span = behavior["duration"]
    if sum(p.count for p in plans) > EXACT:
        total = 0
        for p in plans:
            rounds = floor(p.life/span)+2 if p.loop else 1
            steady = floor(min(p.life*p.rate, 1e15))+1+rounds
            total += min(p.steady*rounds, steady)+(p.count-p.steady)*rounds
        return total
    births = [np.sort(p.offsets()) for p in plans]
    # 同時数は発生の瞬間に最大となる。ループは寿命を超えた周期で一定の繰り返しになる。
    base = ceil(max(p.life for p in plans)/span)*span if plans[0].loop else 0
    moments = base+np.unique(np.concatenate(births))
    total = np.zeros(len(moments), np.int64)
    for p, offsets in zip(plans, births):
        def born(t):
            if not p.loop:
                return np.searchsorted(offsets, t, side="right")
            rounds = np.floor(t/span)
            return rounds.astype(np.int64)*len(offsets)+np.searchsorted(offsets, t-rounds*span, side="right")

        # 1e-9 は、ちょうど寿命を迎える粒子を丸め誤差で数えないための余裕。
        total += born(moments+1e-9)-born(moments-p.life+1e-9)
    return int(total.max())


def limit(doc):
    return doc.project.get("limits", {}).get("maxParticles", 10000)


def behavior_of(doc, name=None):
    items = doc.definition["behaviors"]
    found = next((b for b in items if name is None or b["id"] == name), None)
    if found is None:
        raise Problem("BEHAVIOR_NOT_FOUND", str(name or "挙動がありません"))
    return found


def lone(doc, name):
    """アニメーションの確認用に、対象のパーツ 1 件を画面中央へ置いた複合スプライトを作る。"""
    if name not in doc.animations:
        raise Problem("ANIMATION_NOT_FOUND", str(name))
    rows = doc.animations[name]["tracks"]
    if not rows:
        raise Problem("TRACK_NOT_FOUND", f"{name} に対象のパーツがありません")
    return solo(doc, rows[0]["elementId"])


def solo(doc, key):
    """パーツ 1 件だけを画面中央へ置いた複合スプライト。"""
    item = dict(parentId=None, anchor=dict(x=.5, y=.5), position=dict(x=0, y=0), visible=True, priority=0)
    return replace(doc, definition=dict(type="CompositeSprite", formatVersion=VERSION, elements=[item | doc.nodes[key]],
                                        blendMode="Alpha", useGroupOpacity=False))


def choose_seed(behavior, seed=None):
    """今回の乱数値。呼び出し側は使った値を必ず表示する。"""
    if seed is None:
        if behavior["random"]["mode"] == "Fixed":
            return behavior["random"]["seed"]
        now = time_ns()
        return int(mix(np.array([now & 0xFFFFFFFF], np.uint32), now >> 32)[0]) & 0x7FFFFFFF
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= 0x7FFFFFFF:
        raise Problem("INVALID_ARGUMENT", "seed は 0～2147483647 の整数です", 2)
    return seed


def travel(position, velocity, gravity, drag, radial, tangential, age):
    """発生時を起点に 1/60 秒刻みで進め、刻みの間は線形補間する。"""
    dt = 1/FPS
    ticks = age*FPS
    whole = np.floor(ticks).astype(np.int64)
    part_ = (ticks-whole)[:, None]
    fade = np.exp(-drag*dt)[:, None]
    swirl = bool(radial.any() or tangential.any())

    def step(p, v, n):
        a = gravity
        if swirl:
            r = np.hypot(p[:, 0], p[:, 1])
            unit = np.divide(p, r[:, None], out=np.zeros_like(p), where=r[:, None] >= 1e-6)
            a = gravity+radial[:n, None]*unit+tangential[:n, None]*np.stack([-unit[:, 1], unit[:, 0]], axis=1)
        after = (v+a*dt)*fade[:n]
        return p+(v+after)*dt/2, after

    if not swirl and not drag.any():
        # 加速度が一定で減衰がなければ、刻みごとの計算と同じ値を直接求められる。
        t = (whole*dt)[:, None]
        p, v = position+velocity*t+gravity*t*t/2, velocity+gravity*t
    else:
        order = np.argsort(-whole, kind="stable")
        back = np.argsort(order, kind="stable")
        p, v, fade, part_ = position[order], velocity[order], fade[order], part_[order]
        radial, tangential = radial[order], tangential[order]
        falling = -whole[order]
        for i in range(int(whole.max(initial=0))):
            n = int(np.searchsorted(falling, -i, side="left"))
            p[:n], v[:n] = step(p[:n], v[:n], n)
    q, w = step(p, v, len(p))
    p, v = p+(q-p)*part_, v+(w-v)*part_
    if swirl or drag.any():
        return p[back], v[back]
    return p, v


class Player:
    """1 回の再生条件。乱数の値を固定し、任意の時刻の状態を返す。"""

    def __init__(self, doc, name=None, seed=None, loop=None):
        self.doc = doc
        self.behavior = behavior_of(doc, name)
        self.loop = self.behavior["loop"] if loop is None else loop
        self.seed = choose_seed(self.behavior, seed)
        self.estimate = estimate(self.behavior, self.loop)
        if self.estimate > limit(doc):
            raise Problem("LIMIT_EXCEEDED", f"{self.behavior['id']} の粒子数 {self.estimate} が上限を超えています")
        self.plans = schedules(self.behavior, self.loop)
        self.bases = [stream(self.seed, e["id"]) for e in self.behavior["emitters"]]

    def _random(self, base, cycle, index, channel, span=None):
        u = draws(base, cycle, index, channel)/2**32
        return u if span is None else span["min"]+(span["max"]-span["min"])*u

    def finish(self):
        """非ループで最後の粒子が消える秒数。ループは None。"""
        if self.loop:
            return None
        end = 0.
        for e, plan, base in zip(self.behavior["emitters"], self.plans, self.bases):
            cycle, index, birth = plan.between(plan.last-plan.life, plan.last)
            if len(birth):
                life = self._random(base, cycle, index, LIFETIME, e["initial"]["lifetime"])
                end = max(end, float((birth+life).max()))
        return max(0., end-self.behavior["warmupTime"])

    def clouds(self, time, emitters=None):
        if not np.isfinite(time) or time < 0:
            raise Problem("INVALID_ARGUMENT", "時刻は 0 以上の有限値で指定してください", 2)
        now = time+self.behavior["warmupTime"]
        try:
            with np.errstate(over="raise", invalid="raise", divide="raise"):
                return [self._cloud(e, plan, base, now)
                        for e, plan, base in zip(self.behavior["emitters"], self.plans, self.bases)
                        if emitters is None or e["id"] in emitters]
        except FloatingPointError as exc:
            raise Problem("TRANSFORM_ERROR", f"{self.behavior['id']} {time} 秒で数値限界を超えました") from exc

    def _cloud(self, e, plan, base, now):
        cycle, index, birth = plan.between(now-plan.life, now)
        start = e["initial"]
        life = self._random(base, cycle, index, LIFETIME, start["lifetime"])
        age = now-birth
        order = np.lexsort((index, cycle, birth))
        order = order[(age[order] >= 0) & (age[order] < life[order])]
        cycle, index, birth, age, life = (a[order] for a in (cycle, index, birth, age, life))

        def pick(channel, span=None):
            return self._random(base, cycle, index, channel, span)

        place, heading = self._launch(e["shape"], start, pick)
        angle = np.radians(heading)
        velocity = np.stack([np.cos(angle), np.sin(angle)], axis=1)*pick(SPEED, start["speed"])[:, None]
        force = e["forces"]
        gravity = np.array([force["gravity"]["x"], force["gravity"]["y"]], float)
        position, velocity = travel(
            place, velocity, gravity, pick(DRAG, force["drag"]),
            pick(RADIAL, force["radialAcceleration"]), pick(TANGENTIAL, force["tangentialAcceleration"]), age)
        rotation = pick(ROTATION, start["rotation"])+pick(SPIN, start["angularVelocity"])*age
        if e["orientation"] == "Velocity":
            moving = velocity.any(axis=1)
            rotation = rotation+np.where(moving, np.degrees(np.arctan2(velocity[:, 1], velocity[:, 0])), heading)
        part_, frame = self._part(e, age, life, pick)
        low, high = rgba(start["color"]["min"])/255., rgba(start["color"]["max"])/255.
        t = age/life
        return Cloud(
            e, cycle, index, birth, age, life, position+[e["offset"]["x"], e["offset"]["y"]], velocity, rotation,
            pick(SCALE, start["scale"])*over_life(e["scaleOverLife"], t)[:, 0],
            (low+(high-low)*pick(COLOR)[:, None])*over_life(e["colorOverLife"], t, True), frame, part_)

    @staticmethod
    def _launch(shape, start, pick):
        a, b = pick(PLACE_A), pick(PLACE_B)
        if shape["type"] == "Circle":
            inner, outer = shape["innerRadius"]**2, shape["radius"]**2
            radius, angle = np.sqrt(inner+a*(outer-inner)), np.radians(360*b)
            place = np.stack([np.cos(angle), np.sin(angle)], axis=1)*radius[:, None]
        elif shape["type"] == "Rectangle":
            place = np.stack([(a-.5)*shape["width"], (b-.5)*shape["height"]], axis=1)
        else:
            place = np.zeros((len(a), 2))
        u = pick(DIRECTION)
        fan = start["spread"]*(2*u-1)
        if start["directionMode"] == "Fixed":
            return place, start["direction"]+fan
        outward = np.degrees(np.arctan2(place[:, 1], place[:, 0]))
        return place, np.where(place.any(axis=1), outward+fan, 360*u)

    def _part(self, e, age, life, pick):
        element = self.doc.nodes[e["elementId"]]
        use = e["animation"]
        if use is None:
            return part(element, {}, np.zeros(len(age))), None
        anim = self.doc.animations[use["name"]]
        end = duration(anim)
        frame = age*FPS*use["speed"]
        if use["mode"] == "FitLifetime":
            frame = age/life*end
        elif use["mode"] == "Loop" and end:
            if use["randomStart"]:
                frame = frame+pick(START)*end
            frame = frame % end
        frame = np.minimum(frame, end)
        row = next(iter(anim["tracks"]), {})
        return part(element, row, frame), frame


def validate(doc):
    """定義全体の参照と範囲を検査し、続行できる問題を (code, 内容) で返す。"""
    warnings = []
    behaviors = doc.definition["behaviors"]

    def unique(items, where):
        seen = set()
        for item in items:
            if item["id"].lower() in seen:
                raise Problem("DUPLICATE_ID", f"{where}{item['id']}")
            seen.add(item["id"].lower())

    for name, anim in doc.animations.items():
        if len(anim["tracks"]) > 1 or anim.get("events") or any(row.get("priority") for row in anim["tracks"]):
            raise Problem("INVALID_ANIMATION", f"{name} はトラック 1 件とし、イベントと優先度を使わないでください")
        for row in anim["tracks"]:
            if row["elementId"] not in doc.nodes:
                raise Problem("ELEMENT_NOT_FOUND", f"{name} {row['elementId']}")
    unique(behaviors, "")
    if not behaviors:
        warnings.append(("NO_BEHAVIOR", "挙動がありません"))
    parts, motions = set(), set()
    for behavior in behaviors:
        unique(behavior["emitters"], behavior["id"]+" ")
        if not behavior["emitters"]:
            warnings.append(("NO_EMITTER", f"{behavior['id']} にエミッターがありません"))
        for e in behavior["emitters"]:
            where = f"{behavior['id']} {e['id']}"
            _emitter(doc, behavior["duration"], e, where)
            parts.add(e["elementId"])
            if e["animation"]:
                motions.add(e["animation"]["name"])
                if not any(len(row) > 1 for row in doc.animations[e["animation"]["name"]]["tracks"]):
                    warnings.append(("EMPTY_ANIMATION", f"{where} {e['animation']['name']} にキーがありません"))
            if not Schedule(e, behavior["duration"], False).count:
                warnings.append(("NO_EMISSION", f"{where} は粒子を発生しません"))
        count = estimate(behavior)
        if count > limit(doc):
            raise Problem("LIMIT_EXCEEDED", f"{behavior['id']} の粒子数 {count} が上限を超えています")
    for code, label, items, using in (
            ("UNUSED_ELEMENT", "パーツ", doc.nodes, parts),
            ("UNUSED_IMAGE", "画像", doc.images, used(doc)),
            ("UNUSED_ANIMATION", "アニメーション", doc.animations, motions)):
        warnings.extend((code, f"未使用の{label}です {name}") for name in items if name not in using)
    return warnings


def _emitter(doc, span, e, where):
    def bad(code, text):
        raise Problem(code, f"{where} {text}")

    if e["elementId"] not in doc.nodes:
        bad("ELEMENT_NOT_FOUND", e["elementId"])
    use = e["animation"]
    if use:
        if use["name"] not in doc.animations:
            bad("ANIMATION_NOT_FOUND", use["name"])
        if any(r["elementId"] != e["elementId"] for r in doc.animations[use["name"]]["tracks"]):
            bad("INVALID_ANIMATION", f"{use['name']} の対象がエミッターのパーツと異なります")
        if use["mode"] == "FitLifetime" and use["speed"] != 1:
            bad("INVALID_ANIMATION", "FitLifetime の speed は 1 です")
        if use["randomStart"] and use["mode"] != "Loop":
            bad("INVALID_ANIMATION", "randomStart は Loop だけで使えます")
    for group in (e["initial"], e["forces"]):
        for name, value in group.items():
            if isinstance(value, dict) and "min" in value and name != "color" and value["min"] > value["max"]:
                bad("INVALID_RANGE", f"{name} の最小値が最大値を超えています")
    shape = e["shape"]
    if shape["type"] == "Circle" and shape["innerRadius"] > shape["radius"]:
        bad("INVALID_RANGE", "innerRadius が radius を超えています")
    emission = e["emission"]
    end = span if emission["endTime"] is None else emission["endTime"]
    if not emission["startTime"] <= end <= span:
        bad("INVALID_TIME", "発生期間が範囲外です")
    if any(b["time"] >= span for b in emission["bursts"]):
        bad("INVALID_TIME", "一斉発生の時刻は duration 未満です")
    for name in ("scaleOverLife", "colorOverLife"):
        if any(a["time"] >= b["time"] for a, b in zip(e[name], e[name][1:])):
            bad("INVALID_KEY_ORDER", f"{name} の時刻は昇順で重複なしとしてください")
