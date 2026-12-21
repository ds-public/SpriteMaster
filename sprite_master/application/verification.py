"""配布予定の全画像を照合後、指定時刻を一コマずつ比較する。"""

import numpy as np

from .preview import compare, query
from ..core.model import Problem
from ..core.motion import duration, evaluate, FIELDS
from ..core.particles import Player, lone, solo

MODES = {"standard": "Standard", "detailed": "Detailed", "all-frames": "AllFrames"}


def times(anim, mode):
    end = duration(anim)
    points = {0}
    for row in anim["tracks"]:
        for prop in FIELDS:
            prev = 0
            for key in row.get(prop, []):
                t = key["frame"]
                points.add(t)
                if prop == "image":
                    points.update([max(0, t-1), min(end, t+1)])
                if mode != "standard":
                    points.add((prev+t)/2)
                prev = t
    if mode == "all-frames":
        points.update(range(end+1))
    return sorted(points)


def moments(play, mode):
    """挙動の比較時刻。標準は開始から終了まで（ループは 1 周期）の 4 等分点。"""
    end = play.behavior["duration"] if play.loop else play.finish()
    points = {round(end*i/4, 6) for i in range(5)}
    if mode != "standard":
        # 0.1 秒間隔の時刻は 1/60 秒間隔にすべて含まれる。
        rate = 60 if mode == "all-frames" else 10
        points.update(round(i/rate, 6) for i in range(int(end*rate)+1))
    return sorted(points)


def views(doc, mode):
    """比較する姿勢の一覧。(エラーに示す条件, 描画する状態, 再生条件) を返す。"""
    if not doc.particle:
        yield dict(animation=None, frame=None), doc, {}
    for key in doc.nodes if doc.particle else []:
        yield dict(animation=None, frame=None, element=key), solo(doc, key), {}
    for name, anim in doc.animations.items():
        if doc.particle and not anim["tracks"]:
            continue
        base = lone(doc, name) if doc.particle else doc
        for frame in times(anim, mode):
            yield dict(animation=name, frame=frame), evaluate(base, name, frame), {}
    for b in doc.definition["behaviors"] if doc.particle else []:
        play = replay(doc, b)
        for t in moments(play, mode):
            yield dict(animation=None, frame=None, behavior=b["id"], time=t), doc, dict(_player=play, time=t)


def replay(doc, behavior):
    return Player(doc, behavior["id"], 0 if behavior["random"]["mode"] == "Time" else None, None)


def amount(doc, mode):
    if not doc.particle:
        return 1+sum(len(times(a, mode)) for a in doc.animations.values())
    return (len(doc.nodes) + sum(len(times(a, mode)) for a in doc.animations.values() if a["tracks"]) +
            sum(len(moments(replay(doc, b), mode)) for b in doc.definition["behaviors"]))


def check(a, b, **context):
    if np.array_equal(a, b):
        return
    exc = Problem("IMAGE_DIFFERENCE", str(context), 8)
    exc.value = context
    exc.details = compare(a, b, {"size-mode": "pad", "align": "topleft"})[0]
    raise exc


def verify(pairs, mode, report, progress, infos):
    count = 2*sum(amount(src, mode) for src, _ in pairs)
    images = sum(len(src.images) for src, _ in pairs)
    report.update(verificationPlan=dict(imageCount=images, animationCount=sum(len(s.animations) for s, _ in pairs),
                                        plannedComparisons=count, highWorkload=count >= 10000),
                  verifiedImages=0, verifiedComparisons=0, verifyMode=MODES[mode])
    if count >= 10000:
        infos.append(dict(code="LARGE_VERIFICATION", message=f"描画比較 {count} 回"))
        progress("Large", count)
    for source, out in pairs:
        for name in sorted(source.images):
            progress("Pixels", name)
            check(source.images[name], out.images[name], target=source.target, stage="Pixels", image=name)
            report["verifiedImages"] += 1
    for source, out in pairs:
        for (context, a, one), (_, b, two) in zip(views(source, mode), views(out, mode), strict=True):
            label = " ".join(str(v) for v in context.values())
            for method in ("Nearest", "Bilinear"):
                progress("Verify", f"{source.target} {label} {method} {report['verifiedComparisons']+1}/{count}")
                opts = {"filter": method.lower()}
                check(query(None, a, "sample", opts | one), query(None, b, "sample", opts | two),
                      target=source.target, stage="Render", filter=method, **context)
                report["verifiedComparisons"] += 1
