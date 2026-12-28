"""アニメーションステート群の再生。documents/15-AnimationStates.md の第 4 節に従う。時刻の単位はフレーム。

つなぐ途中の値も時刻だけから決めるため、経過時間をどう分けても結果は同じになる。
"""

from dataclasses import dataclass, replace
from math import ceil, floor, isfinite
from operator import eq, ge, gt, le, lt, ne

from .colors import hex_color, rgba
from .model import Problem
from .motion import FIELDS, FRAME, base, duration, sample
from .states import group_of, home, leads, marker_frame

COMPARE = dict(Equal=eq, NotEqual=ne, Greater=gt, GreaterOrEqual=ge, Less=lt, LessOrEqual=le)
# つなぐ間に補間する項目。ほかは一度に切り替える
BLENDED = ("position", "rotation", "scale", "color")
# つなぐ途中で次へ移ることを繰り返したときに、さかのぼる数
CHAIN = 8
# 同じ時刻に、1 つのレイヤーで遷移できる回数
REPEAT = 16


def tidy(value):
    """足し算の端数で、イベントや終わりの判定がずれないようにする。"""
    value = round(value, 6)
    return int(value) if value == int(value) else value


def between(prop, start, end, rate):
    """つなぐ途中の値。回転は、何周していても近いほうへ回す。"""
    if prop == "rotation":
        return start+((end-start+180) % 360-180)*rate
    if prop == "color":
        pairs = zip(rgba(start).tolist(), rgba(end).tolist())
        return hex_color(floor(a+(b-a)*rate+.5) for a, b in pairs)
    if prop == "position":
        return {k: start[k]+(end[k]-start[k])*rate for k in start}
    return max(0., start+(end-start)*rate)


@dataclass
class Clip:
    """1 つのレイヤーでの再生。animation が None なら「なし」で、下のレイヤーの値を使う。

    blend が正なら、始めながら previous からつなぐ。負なら、その分だけ始まりを遅らせ、その間につなぐ。
    """

    animation: str | None
    started: float
    loop: bool = False
    blend: int = 0
    previous: "Clip | None" = None

    def rate(self, now):
        return min(1, max(0, tidy(now-self.started)/abs(self.blend))) if self.blend else 1

    def before(self, now):
        """前の再生と、それを調べる時刻。遅らせる間は、遷移した時刻の姿で止めておく。"""
        return self.previous, self.started if self.blend < 0 else now


def trimmed(clip, now):
    """つなぎ終えたものと、さかのぼる数を超えたものを除く。"""
    item, count = clip, 0
    while item is not None:
        if count == CHAIN or item.rate(now) == 1:
            item.previous = None
        item, now = item.before(now)
        count += 1
    return clip


class Playing:
    """1 つのレイヤーの、今のステート。"""

    def __init__(self, data):
        self.data, self.states = data, {s["id"]: s for s in data["states"]}
        self.state = self.anim = self.clip = self.passed = None
        self.origin = self.length = 0       # 0 フレーム目の時刻と、アニメーションの尺
        self.repeated = 0

    def at(self, now):
        """今の位置と、終わりの時機か。ループの切れ目は、前の周の終わりとして返す。"""
        at = tidy(now-self.origin)
        if self.clip.loop and self.length and at > 0:
            rest = tidy(at % self.length)
            return (self.length, True) if rest in (0, self.length) else (rest, False)
        return at, at >= self.length

    def position(self, now):
        """再生位置。始まりを遅らせている間は 0。"""
        at = tidy(max(0, now-self.origin))
        return tidy(at % self.length) if self.clip.loop and self.length else min(at, self.length)


class Machine:
    """グループの 1 回の再生。log には、遷移と通過したイベントを起きた順に加える。"""

    def __init__(self, doc, group, state=None, blend=0):
        self.doc, self.group = doc, group_of(doc, group)
        self.kinds = {p["id"]: p for p in self.group["parameters"]}
        self.values = {k: p.get("default", 0 if p["type"] == "Number" else False) for k, p in self.kinds.items()}
        self.now, self.limits, self.log, self.stopped = 0, {}, [], []
        self.told = 0       # update で返し終えた log の数
        self.layers = [Playing(row) for row in self.group["layers"] if row["states"]]
        if state is not None:
            home(self.group, state)
        for item in self.layers:
            self._enter(item, state if state in item.states else item.data["initial"], blend)
        self._begin(self.layers)
        self.settled = 0 if self.calm else None

    # --- 操作

    def play(self, state, blend=0):
        """条件と時機を調べずに、ステートへ移る。ほかのレイヤーは変えない。"""
        home(self.group, state)
        item = next(i for i in self.layers if state in i.states)
        self.settled = None
        self._enter(item, state, blend)
        self._begin([item])
        self._check()

    def set(self, name, value=True):
        if name not in self.kinds:
            raise Problem("PARAMETER_NOT_FOUND", name)
        kind = self.kinds[name]["type"]
        number = isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)
        if not (number if kind == "Number" else isinstance(value, bool)):
            raise Problem("INVALID_CONDITION", f"{name}（{kind}）に {value} は使えません")
        self.values[name] = value
        self.limits.pop(name, None)
        if kind == "Trigger" and value and "holdFrames" in self.kinds[name]:
            self.limits[name] = tidy(self.now+self.kinds[name]["holdFrames"])

    def update(self, frames):
        """経過時間だけ進め、前の更新の後に起きたことを返す。開始や再生の指示で通知したものも含む。"""
        end = tidy(self.now+frames)
        self._settle()
        while self.now < end:
            self.now = min([end, *(t for t in self._times() if t > self.now)])
            for item in self.layers:
                item.repeated = 0
            for name in [n for n, t in self.limits.items() if t <= self.now]:
                self.values[name] = False
                del self.limits[name]
            for item in self.layers:
                self._notify(item)
            self._settle()
        first, self.told = self.told, len(self.log)
        return self.log[first:]

    @property
    def calm(self):
        """すべてのレイヤーが、パラメータを変えない限り同じ動きを続けるか。"""
        for item in self.layers:
            if item.clip.rate(self.now) < 1:
                return False
            if item.anim is None or item.clip.loop:
                if any(self._met(t) and self._comes(item, t) for t in self._leaving(item)):
                    return False
            elif not item.at(self.now)[1]:
                return False
        return True

    def pose(self):
        """すべてのレイヤーを重ねた姿勢。番号の大きいレイヤーを優先する。"""
        rows = {name: {row["elementId"]: row for row in anim["tracks"]} for name, anim in self.doc.animations.items()}

        def tracks(clip, key):
            return rows[clip.animation].get(key, {}) if clip.animation is not None else {}

        def value(clip, key, prop, initial, lower, now):
            """lower は、下のレイヤーまでの値。アニメーションが動かさない項目は、これを使う。"""
            if clip is None:
                return lower
            keys = tracks(clip, key).get(prop)
            own = sample(prop, keys, initial, self._frame(clip, now)) if keys else lower
            rate = clip.rate(now)
            if rate == 1 or prop not in BLENDED and clip.blend > 0:
                return own
            source, time = clip.before(now)
            prior = value(source, key, prop, initial, lower, time)
            return between(prop, prior, own, rate) if prop in BLENDED else prior

        elements = []
        for item in self.doc.elements:
            found = {}
            for layer in self.layers:
                moved, clip, now = set(), layer.clip, self.now
                while clip is not None:
                    moved |= {p for p in FIELDS if tracks(clip, item["id"]).get(p)}
                    clip, now = clip.before(now) if clip.rate(now) < 1 else (None, now)
                found |= {p: value(layer.clip, item["id"], p, base(item, p), found.get(p, base(item, p)), self.now)
                          for p in moved}
            elements.append(item | found)
        return replace(self.doc, tints={}, definition=dict(self.doc.definition, elements=elements))

    # --- 計算

    def _frame(self, clip, now):
        length = duration(self.doc.animations[clip.animation])
        at = tidy(max(0, now-clip.started-max(0, -clip.blend)))
        return at % length if clip.loop and length else min(at, length)

    def _leaving(self, item):
        """今のステートから使う遷移。「どのステートからでも」を先に調べる。"""
        rows = [t for t in item.data["transitions"] if leads(item.state["id"], t)]
        return sorted(rows, key=lambda t: t["from"] != "*")

    def _times(self):
        """次に何かが起きる時刻の候補。"""
        yield from self.limits.values()
        for item in self.layers:
            yield tidy(item.clip.started+abs(item.clip.blend))
            if item.anim is None:
                continue
            frames = {0, item.length, *map(FRAME, item.anim.get("events", []))}
            frames |= {marker_frame(item.anim, t) for t in self._leaving(item) if t["when"] == "Marker"}-{None}
            lap = max(0, int((self.now-item.origin)//item.length)) if item.clip.loop and item.length else 0
            for start in (lap, lap+1) if item.clip.loop else (0,):
                yield from (tidy(item.origin+start*item.length+frame) for frame in frames)

    def _enter(self, item, name, blend):
        item.state = item.states[name]
        item.anim = self.doc.animations.get(item.state["animation"])
        if item.anim is None:
            blend = max(0, blend)
        item.length = duration(item.anim) if item.anim is not None else 0
        item.origin, item.passed = tidy(self.now+max(0, -blend)), None
        item.clip = trimmed(Clip(item.state["animation"] if item.anim is not None else None, self.now,
                                 bool(item.state.get("loop")), blend, item.clip if blend else None), self.now)

    def _begin(self, items):
        """移った時刻に始まるステートの、0 フレーム目のイベント。"""
        for item in items:
            self._notify(item)

    def _notify(self, item):
        if item.anim is None or item.passed == self.now:
            return
        item.passed = self.now
        at, end = item.at(self.now)
        items = item.anim.get("events", [])
        found = [e for e in items if e["frame"] == at]
        if item.clip.loop and item.length and end:
            found += [e for e in items if e["frame"] == 0]
        for event in found:
            entry = dict(frame=self.now, type="Event", layer=item.data["layer"], state=item.state["id"],
                         name=event["name"], value=event["value"])
            signals = [s["parameter"] for s in item.state.get("signals", []) if s["marker"] == event["name"]]
            for name in signals:
                self.set(name)
            self.log.append(entry | (dict(signals=signals) if signals else {}))

    def _met(self, transition):
        for item in transition.get("conditions", []):
            value = self.values[item["parameter"]]
            if not (COMPARE[item["compare"]](value, item["value"]) if "compare" in item else
                    value == item.get("value", True)):
                return False
        return True

    @staticmethod
    def _comes(item, transition):
        """今のステートを続ければ、遷移の時機が来るか。"""
        return transition["when"] != "Marker" or item.anim is not None and marker_frame(item.anim, transition) is not None

    def _open(self, item, transition):
        if transition["when"] == "Immediate":
            return True
        if item.anim is None:
            return transition["when"] == "End"
        at, end = item.at(self.now)
        if transition["when"] == "End":
            return end
        frame = marker_frame(item.anim, transition)
        return frame is not None and at >= frame

    def _settle(self):
        while True:
            chosen = []
            for item in self.layers:
                found = next((t for t in self._leaving(item) if self._open(item, t) and self._met(t)), None)
                if found is None:
                    continue
                if item.repeated < REPEAT:
                    chosen.append((item, found))
                elif (self.now, item.data["layer"]) not in self.stopped:
                    self.stopped.append((self.now, item.data["layer"]))
            if not chosen:
                break
            self.settled = None
            for _, found in chosen:
                for condition in found.get("conditions", []):
                    if self.kinds[condition["parameter"]]["type"] == "Trigger":
                        self.values[condition["parameter"]] = False
                        self.limits.pop(condition["parameter"], None)
            for item, found in chosen:
                self.log.append(dict(frame=self.now, type="Transition", layer=item.data["layer"], to=found["to"],
                                     index=item.data["transitions"].index(found)) | {"from": item.state["id"]})
                self._enter(item, found["to"], found["blend"])
                item.repeated += 1
            self._begin([item for item, _ in chosen])
        self._check()

    def _check(self):
        """落ち着いた時刻。動きが残っている間は None。"""
        if not self.calm:
            self.settled = None
        elif self.settled is None:
            self.settled = self.now


class Trial:
    """1 つの遷移の前後だけを確かめる再生。条件は満たしたものとし、ほかの遷移とトリガーは使わない。

    時刻は、元のアニメーションの始まりを 0 とする。at は遷移する時刻で、時機から決まらなければ None。
    moment は、時機が「すぐ」のときに試す時刻。
    """

    AROUND = 30         # 遷移の前と、つなぎ終えた後に示すフレーム数

    def __init__(self, doc, group, layer, transition, source, moment=None):
        found = group_of(doc, group)
        self.source, self.target = (home(found, key)[1] for key in (source, transition["to"]))
        anim, after = (doc.animations.get(state["animation"]) for state in (self.source, self.target))
        self.silent = anim is None
        self.length, self.target_length = (duration(a) if a is not None else 0 for a in (anim, after))
        self.group, self.layer, self.marker = group, layer, None
        if transition["when"] == "Marker":
            if anim is not None:
                self.marker = marker_frame(anim, transition | dict(offset=0))
                self.at = marker_frame(anim, transition)
            else:
                self.at = None
        elif transition["when"] == "End":
            self.at = self.length
        else:
            self.at = max(0, min(self.length, int(self.length)//2 if moment is None else moment))
        self.blend = transition["blend"] if after is not None else max(0, transition["blend"])
        at = self.at or 0
        # 0 より前も示せるよう、ループは前の周から、「なし」は手前から始めておく
        early = max(0, self.AROUND-at)
        self.lead = (early if self.silent else
                     ceil(early/self.length)*self.length if self.source.get("loop") and self.length else 0)
        self.begin = max(at-self.AROUND, -self.lead)
        self.start = at+max(0, -self.blend)         # 先のアニメーションの 0 フレーム目
        self.end = at+abs(self.blend)+self.AROUND
        quiet = found | dict(layers=[row | dict(transitions=[], states=[
            {k: v for k, v in state.items() if k != "signals"} for state in row["states"]]) for row in found["layers"]])
        self.doc = replace(doc, groups=[quiet])

    def pose(self, frame):
        """その時刻の、すべてのレイヤーを重ねた姿勢。"""
        machine = Machine(self.doc, self.group, self.source["id"])
        at = frame if self.at is None else min(frame, self.at)
        machine.update(max(0, at+self.lead))
        if self.at is not None and frame >= self.at:
            machine.play(self.target["id"], self.blend)
            machine.update(frame-self.at)
        return machine.pose()
