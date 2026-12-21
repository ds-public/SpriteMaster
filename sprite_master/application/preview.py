"""静止姿勢の問い合わせ、出力矩形と PNG 比較。"""

import math
import re

import numpy as np

from ..core import behaviors
from ..core.colors import NOTATION, hex_color, rgba, valid
from ..core.model import Problem
from ..core.particle_scene import ParticleScene
from ..core.particles import Player, behavior_of
from ..core.scene import Scene
from ..core.rendering import draw, visible


def rect(box):
    if box is None:
        return None
    x, y, right, top = box
    return dict(x=x, y=y, width=right-x, height=top-y)


def choice(value, *allowed):
    if value not in allowed:
        raise ValueError(f"{value} は指定できません")
    return value


def color(value):
    if not valid(value):
        raise ValueError(NOTATION)
    return tuple(rgba(value).tolist())


# パーティクルの挙動だけで使う指定。
PLAYBACK = {"behavior", "time", "seed", "emitter", "origin"}


def player(doc, opts):
    """同じ応答の中で乱数の値を変えないよう、1 回の再生条件を使い回す。"""
    if "_player" in opts:
        return opts["_player"]
    seed = opts.get("seed")
    if seed is not None and not re.fullmatch(r"\d+", str(seed)):
        raise ValueError("--seed は 0～2147483647 の整数です")
    result = Player(doc, opts.get("behavior"), None if seed is None else int(seed), opts.get("loop"))
    if "emitter" in opts:
        behaviors.find(result.behavior["emitters"], opts["emitter"], "EMITTER_NOT_FOUND")
    return result


def moment(value):
    time = float(value)
    if not math.isfinite(time) or time < 0:
        raise ValueError("時刻は 0 以上の秒数で指定してください")
    return time


def particles(doc, opts, *screen):
    play = player(doc, opts)
    origin = None
    if "origin" in opts:
        origin = tuple(map(float, opts["origin"].split(",")))
        if len(origin) != 2 or not all(map(math.isfinite, origin)):
            raise ValueError("--origin X,Y を指定してください")
    return ParticleScene(play, moment(opts.get("time", 0)), *screen, origin=origin,
                         emitters={opts["emitter"]} if "emitter" in opts else None)


def glows(doc, opts):
    """通常合成を指定しない限り、加算のエミッターを含む挙動は不透明な背景に描く。"""
    if "blend-mode" in opts:
        return opts["blend-mode"] == "additive"
    if doc.particle:
        return any(e["blendMode"] == "Additive" and opts.get("emitter", e["id"]) == e["id"]
                   for e in behavior_of(doc, opts.get("behavior"))["emitters"])
    return doc.definition.get("blendMode", "Alpha") == "Additive"


def simulate(doc, opts):
    """指定時刻の全粒子を描画順に返す。位置は発生原点からの相対値。"""
    play = player(doc, opts)
    time = moment(opts.get("time", 0))
    items = []
    for cloud in play.clouds(time, {opts["emitter"]} if "emitter" in opts else None):
        part = cloud.part
        colors = np.floor(cloud.color*255+.5).astype(np.uint8)
        for i in range(len(cloud.age)):
            items.append(dict(
                emitterId=cloud.emitter["id"], cycle=int(cloud.cycle[i]), index=int(cloud.index[i]),
                age=float(cloud.age[i]), lifetime=float(cloud.lifetime[i]),
                position=dict(x=float(cloud.position[i, 0]), y=float(cloud.position[i, 1])),
                velocity=dict(x=float(cloud.velocity[i, 0]), y=float(cloud.velocity[i, 1])),
                rotation=float(cloud.rotation[i]), scale=float(cloud.scale[i]),
                color=hex_color(colors[i]), image=part.names[part.image[i]],
                visible=bool(part.visible[i]),
                animationFrame=None if cloud.frame is None else float(cloud.frame[i])))
    return dict(behavior=play.behavior["id"], seed=play.seed, loop=play.loop, time=time, finishTime=play.finish(),
                particleEstimate=play.estimate, count=len(items), particles=items)


def query(storage, doc, cmd, opts):
    if not doc.particle and opts.keys() & PLAYBACK:
        raise Problem("UNSUPPORTED_TARGET", "挙動の指定はパーティクル専用です")
    cfg = doc.preview
    w, h = cfg.get("width", 384), cfg.get("height", 216)
    if "screen" in opts:
        w, h = map(int, opts["screen"].split("x"))
    scale = float(opts.get("scale", cfg.get("scale", 1)))
    snap = choice(opts.get("pixel-snap", "on" if cfg.get("pixelSnap", True) else "off"), "on", "off")
    if doc.particle:
        if "frame" in opts:
            raise ValueError("--frame には --animation が必要です。挙動は --time で指定してください")
        opts = opts | {"_player": player(doc, opts)}
        scene = particles(doc, opts, w, h, scale, snap == "on")
    else:
        scene = Scene(doc, w, h, scale, snap == "on")
    if cmd == "pose":
        worlds = {None: dict(rotation=0, flipX=False, flipY=False)}
        result = {}
        for k in doc.branch(None):
            if k is None:
                continue
            item, pose = doc.nodes[k], scene.poses[k]
            parent = worlds[item["parentId"]]
            sign = -1 if parent["flipX"] != parent["flipY"] else 1
            x, y = pose.matrix[:2, 2]
            world = worlds[k] = dict(position=dict(x=float(x), y=float(y)), scale=pose.scale,
                                     rotation=parent["rotation"]+sign*item["rotation"],
                                     flipX=parent["flipX"] ^ item["flipX"],
                                     flipY=parent["flipY"] ^ item["flipY"])
            result[k] = dict(elementId=k, local={field: item[field] for field in world},
                             world=world, visible=pose.visible, image=item["image"],
                             color=item["color"], priority=item["priority"], size=item["size"])
        if "element" in opts and opts["element"] not in result:
            raise Problem("ELEMENT_NOT_FOUND", opts["element"])
        return dict(elements=[result[k] for k in doc.nodes if k == opts.get("element", k)])
    if cmd == "order":
        return dict(elementIds=[item.key for item in reversed(scene.items)])
    if cmd == "hit":
        x, y = map(float, opts["point"].split(","))
        if not math.isfinite(x+y):
            raise ValueError("座標が不正です")
        transparent = opts.get("include-transparent", False)
        return dict(elementIds=scene.hit(x, y, transparent), includeTransparent=transparent)
    method = choice(opts.get("filter", cfg.get("filter", "Nearest").lower()), "nearest", "bilinear")
    settings = dict(linear=method == "bilinear", opacity=float(opts.get("opacity", 1)),
                    factor=float(opts.get("blend-factor", 0)), blend=color(opts.get("blend-color", "#FFFFFFFF")))
    if cmd == "bounds":
        mode = choice(opts.get("mode", "geometry"), "geometry", "visible")
        result = dict(mode=mode, bounds=rect(scene.geometry if mode == "geometry" else visible(scene, **settings)))
        return result | replayed(scene, opts) if doc.particle else result
    area = choice(opts.get("area", "screen"), "screen", "bounds", "custom")
    if ("rect" in opts) != (area == "custom"):
        raise ValueError("custom と --rect を同時に指定してください")
    box = opts.get('_box', scene.screen)
    if area == "custom":
        x, y, width, height = map(float, opts["rect"].split(","))
        if width <= 0 or height <= 0 or not math.isfinite(x+y+width+height):
            raise ValueError("矩形が不正です")
        box = (math.floor(x*scale), math.floor(y*scale),
               math.ceil((x+width)*scale), math.ceil((y+height)*scale))
    if area == "bounds":
        mode = choice(opts.get("bounds-mode", "visible"), "geometry", "visible")
        box = scene.geometry if mode == "geometry" else visible(scene, **settings)
    if "blend-mode" in opts:
        choice(opts["blend-mode"], "alpha", "additive")
    additive = glows(doc, opts)
    bg = opts.get("background", "black" if additive else "transparent")
    if doc.particle and "blend-mode" not in opts:
        # 透明背景では加算を正しく残せないため、全粒子を通常合成にする。
        additive = False if bg in ("transparent", "#00000000") and "background-image" not in opts else None
    bg = {"black": "#FF000000", "white": "#FFFFFFFF", "gray": "#FF808080",
          "transparent": "#00000000"}.get(bg, bg)
    if "background-image" in opts:
        if "background" in opts:
            raise ValueError("背景画像と背景色は同時に指定できません")
        background = opts.get("_image")
        if background is None:
            background = storage.read_png(opts["background-image"])
    else:
        background = bg if bg == "checker" else color(bg)
    pixels = draw(scene, box or (0, 0, 1, 1), additive=additive,
                  background=background, **settings)
    if box is None:
        pixels[:] = 0
    if cmd == "sample":
        return pixels
    storage.output(opts["output"], pixels)
    result = dict(path=opts["output"], width=pixels.shape[1], height=pixels.shape[0])
    return result | replayed(scene, opts) if doc.particle else result


def replayed(scene, opts):
    """同じ結果をもう一度得るために必要な値。"""
    return played(opts["_player"]) | dict(time=moment(opts.get("time", 0)),
                                         particleCount=sum(len(c.age) for c in scene.clouds))


def played(play):
    return dict(behavior=play.behavior["id"], seed=play.seed, loop=play.loop)


def compare(a, b, opts):
    mode = choice(opts.get("size-mode", "strict"), "strict", "pad", "intersection")
    diff = choice(opts.get("diff-mode", "mask"), "mask", "absolute", "overlay")
    align = opts.get("align", "center").replace("-", "").lower()
    if align not in ("topleft", "top", "topright", "left", "center", "right",
                     "bottomleft", "bottom", "bottomright"):
        raise ValueError("整列方向が不正です")
    tolerance = int(opts.get("tolerance", 0))
    if not 0 <= tolerance <= 255:
        raise ValueError("許容差は 0～255 です")
    if mode == "strict" and a.shape != b.shape:
        raise Problem("INVALID_SIZE", "画像寸法が異なります")
    h, w = map(max, zip(a.shape[:2], b.shape[:2]))

    def extent(p):
        dy, dx = h-p.shape[0], w-p.shape[1]
        x = 0 if "left" in align else dx if "right" in align else dx//2
        y = 0 if "top" in align else dy if "bottom" in align else dy//2
        return x, y, x+p.shape[1], y+p.shape[0]

    def pad(p):
        out = np.zeros((h, w, 4), np.uint8)
        x, y, r, t = extent(p)
        out[y:t, x:r] = p
        return out

    if mode == "intersection":
        ax, ay, ar, at = extent(a)
        bx, by, br, bt = extent(b)
        x, y, r, t = max(ax, bx), max(ay, by), min(ar, br), min(at, bt)
        a = a[y-ay:t-ay, x-ax:r-ax]
        b = b[y-by:t-by, x-bx:r-bx]
    elif mode == "pad":
        a, b = pad(a), pad(b)
    delta = np.abs(a.astype(np.int16)-b)
    if opts.get("ignore-transparent-rgb"):
        delta[(a[..., 3] == 0) & (b[..., 3] == 0)] = 0
    changed = delta.max(axis=2) > tolerance
    rows, cols = np.nonzero(changed)
    box = None if not len(rows) else rect((int(cols.min()), int(rows.min()),
                                          int(cols.max())+1, int(rows.max())+1))
    result = dict(width=a.shape[1], height=a.shape[0], identical=not len(rows),
                  changedPixels=len(rows), changedBounds=box, maxChannelDifference=int(delta.max()))
    out = None
    if "output" in opts:
        out = b.copy() if diff == "overlay" else np.zeros_like(a)
        out[changed] = (255, 0, 255, 255)
        if diff == "absolute":
            values = delta[changed]
            rgb = values[:, :3]
            only_alpha = ~rgb.any(axis=1)
            rgb[only_alpha] = values[only_alpha, 3:]
            out[changed, :3] = rgb
    return result, out


def previews(store, before, after, opts):
    """仮適用の前後を同じ画面で評価し、指定された新規 PNG だけを作る。"""
    from pathlib import Path
    from dataclasses import replace

    keys = [k for k in ("before", "preview", "diff") if k in opts]
    if not keys or before.target == "." or ("diff-mode" in opts and "diff" not in opts):
        raise ValueError("対象とプレビューの出力先を確認してください")
    paths = {Path(opts[k]).resolve() for k in keys}
    if len(paths) != len(keys) or any(p.exists() or p.suffix.lower() != ".png" or
                                     any(a.name.lower() in (".spritemaster", "elements") for a in p.parents)
                                     for p in paths):
        raise ValueError("別々の新規 PNG を指定してください")
    pair = (before, replace(after, project=before.project))
    options = opts.copy()
    if "background-image" in opts:
        options["_image"] = store.read_png(opts["background-image"])
    seed = None
    if after.particle:
        options["behavior"] = name = opts.get("behavior") or behavior_of(after)["id"]
        options["seed"] = seed = player(after, options).seed
        known = {b["id"]: {e["id"] for e in b["emitters"]} for b in before.definition["behaviors"]}
        if name not in known or opts.get("emitter") not in known[name] | {None}:
            # 追加前の姿は、粒子のない同名の挙動として描く。
            blank = behaviors.new_behavior(dict(id=name))
            pair = (replace(after, definition=dict(after.definition, behaviors=[blank])), pair[1])
            if "emitter" in options:
                blank["emitters"].append(behaviors.new_emitter(dict(
                    id=options["emitter"], elementId=after.elements[0]["id"], emission=dict(rate=0))))
    additive = any(glows(d, options) for d in pair)
    if additive and "background-image" not in options:
        options.setdefault("background", "black")
    frames = {k: query(store, d, "sample", options) for k, d in zip(("before", "preview"), pair)
              if k in opts or "diff" in opts}
    if "diff" in opts:
        if not additive and ("background" in opts or "background-image" in opts):
            transparent = {k: v for k, v in opts.items() if k not in ("background", "background-image")}
            a, b = (query(store, d, "sample", transparent) for d in pair)
        else:
            a, b = frames["before"], frames["preview"]
        frames["diff"] = compare(a, b, dict(opts, output=opts["diff"]))[1]
    for k in keys:
        store.output(opts[k], frames[k])
    return seed
