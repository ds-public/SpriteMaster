"""60 fps の姿勢評価とイベント走査。再生状態には依存しない。"""

from bisect import bisect_right
from dataclasses import replace
from math import cos, floor, pi, sqrt
from operator import itemgetter
import re

from .colors import hex_color, rgba
from .model import Problem

CONTINUOUS = ("position", "rotation", "scale", "color", "size")
FIELDS = CONTINUOUS + ("image", "visible", "flipX", "flipY", "priority")
FRAME = itemgetter("frame")


def base_curve(name, x):
    if x == 0 or x == 1:
        return x
    if name == "Sine":
        return 1-cos(pi*x/2)
    if name in ("Quad", "Cubic", "Quart", "Quint"):
        return x**(("Quad", "Cubic", "Quart", "Quint").index(name)+2)
    if name == "Expo":
        return 2**(10*x-10)
    if name == "Circ":
        return 1-sqrt(max(0, 1-x*x))
    if name == "Back":
        return 2.70158*x**3-1.70158*x*x
    if name == "Elastic":
        return 2**(10*x-10)*cos(20*pi*(1-x)/3)
    if name == "Bounce":
        u = 1-x
        for end, center, height in ((4/11, 0, 0), (8/11, 6/11, .75),
                                    (10/11, 9/11, 15/16), (1, 21/22, 63/64)):
            if u < end:
                return 1-(121/16*(u-center)**2+height)
    raise Problem("INVALID_EASE", name)


def ease(name, t):
    if t <= 0 or t >= 1:
        return float(t >= 1)
    if name == "Linear":
        return t
    if name == "Step":
        return 0.
    if name.startswith("InOut"):
        if t < .5:
            return base_curve(name[5:], 2*t)/2
        return 1-base_curve(name[5:], 2-2*t)/2
    if name.startswith("Out"):
        return 1-base_curve(name[3:], 1-t)
    return base_curve(name[2:], t)


def arc(delta, direction):
    if not direction:
        return delta if abs(delta) <= 180 or abs(delta) >= 360 else delta-(360 if delta > 0 else -360)
    return direction*(360*(abs(delta)//360)+(delta*direction) % 360)


def extent(anim):
    return max([0, *(e["frame"] for e in anim.get("events", [])),
                *(row[p][-1]["frame"] for row in anim["tracks"] for p in FIELDS if row.get(p))])


def duration(anim):
    return anim["durationFrames"] if "durationFrames" in anim else extent(anim)


# パーティクルのパーツが持たない項目は、動きのない複合スプライト要素と同じ値を使う。
IMPLICIT = dict(position=dict(x=0, y=0), visible=True, priority=0)


def base(item, prop):
    return item[prop] if prop in item else IMPLICIT[prop]


def track(anim, key):
    return next((r for r in anim["tracks"] if r["elementId"] == key), None)


def used(doc):
    return {e["image"] for e in doc.elements} | {
        k["value"] for anim in doc.animations.values() for row in anim["tracks"]
        for k in row.get("image", [])}


def validate(doc):
    warnings = []
    names = set()
    for name, anim in doc.animations.items():
        if not re.fullmatch("[A-Za-z0-9_-]+", name) or name.lower() in names:
            raise Problem("INVALID_NAME", name)
        names.add(name.lower())
        ids = set()
        for row in anim["tracks"]:
            key = row["elementId"]
            if key.lower() in ids:
                raise Problem("DUPLICATE_TRACK", key)
            ids.add(key.lower())
            if key not in doc.nodes:
                warnings.append(f"{name} の参照先 {key} がありません")
            for prop in FIELDS:
                keys = row.get(prop, [])
                if any(a["frame"] >= b["frame"] for a, b in zip(keys, keys[1:])):
                    raise Problem("INVALID_KEY_ORDER", f"{name} {key} {prop}")
            for k in row.get("image", []):
                if k["value"] is not None and k["value"] not in doc.images:
                    raise Problem("IMAGE_NOT_FOUND", k["value"])
        if duration(anim) < extent(anim) or duration(anim) > doc.project.get("limits", {}).get("maxDurationFrames", 216000):
            raise Problem("INVALID_DURATION", name)
    return warnings


def as_key(prop, frame, value):
    if prop in ("position", "size"):
        return dict(frame=frame, **value)
    return dict(frame=frame, value=value)


def value(prop, key):
    if prop in ("position", "size"):
        return {k: v for k, v in key.items() if k not in ("frame", "ease")}
    return key["value"]


def sample(prop, keys, initial, t, precise=False):
    i = bisect_right(keys, t, key=FRAME)
    a = value(prop, keys[i-1]) if i else initial
    start = keys[i-1]["frame"] if i else 0
    if i == len(keys) or prop not in CONTINUOUS or start == t:
        return a
    key = keys[i]
    b = value(prop, key)
    weight = ease(key.get("ease", "Step" if prop == "size" else "Linear"),
                  (t-start)/(key["frame"]-start))
    if prop == "rotation":
        return a+arc(b-a, key.get("direction", 0))*weight
    if prop == "color":
        channels = zip(rgba(a).tolist(), rgba(b).tolist())
        values = [max(0, min(255, x+(y-x)*weight)) for x, y in channels]
        if precise:
            return tuple(v/255 for v in values)
        return hex_color(floor(v+.5) for v in values)
    if prop == "scale":
        return max(0., a+(b-a)*weight)
    result = {k: a[k]+(b[k]-a[k])*weight for k in a}
    return {k: max(0., v) for k, v in result.items()} if prop == "size" else result


def evaluate(doc, name, frame, loop=False):
    if name not in doc.animations:
        raise Problem("ANIMATION_NOT_FOUND", str(name))
    anim = doc.animations[name]
    end = duration(anim)
    t = frame % end if end and loop else min(end, frame)
    rows = {row["elementId"]: row for row in anim["tracks"]}
    elements = []
    tints = {}
    for item in doc.elements:
        row = rows.get(item["id"], {})
        # 表示用の8ビット値とは別に合成前の精度を保持する。
        if row.get("color"):
            tint = sample("color", row["color"], item["color"], t, precise=True)
            if isinstance(tint, tuple):
                tints[item["id"]] = tint
        elements.append(item | {p: sample(p, row[p], base(item, p), t) for p in FIELDS if row.get(p)})
    return replace(doc, tints=tints, definition=dict(doc.definition, elements=elements))


def events(anim, start, stop, loop=False):
    end = duration(anim)
    items = anim.get("events", [])
    if not end or not items or stop <= start:
        return []
    cycles = range(int(start//end), int(stop//end)+1) if loop else (0,)
    return [e for n in cycles for e in items if start < n*end+e["frame"] <= stop]
