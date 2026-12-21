"""左上原点の画素操作。重複を解決してから合成と減色を一度だけ行う。"""

import numpy as np

from .model import Problem
from .palettes import clashes, lookup, palette_hash, restrict, rgba


def over(src, dst):
    s, d = src.astype(np.int64), dst.astype(np.int64)
    a = s[..., 3:] * 255
    b = d[..., 3:] * (255-s[..., 3:])
    total = a+b
    rgb = (s[..., :3]*a+d[..., :3]*b+total//2) // np.maximum(total, 1)
    return np.concatenate((rgb, (total+127)//255), axis=-1).astype(np.uint8)


def write(doc, op, ctx, out, region, value):
    if op.get("blend"):
        value = over(value, out[region])
    out[region] = restrict(doc, op, value, ctx)


def line(a, b, width, height):
    x, y = a
    u, v = b
    swap = abs(v-y) > abs(u-x)
    if swap:
        x, y, u, v, width = y, x, v, u, height
    if x > u:
        x, y, u, v = u, v, x, y
    length = max(1, u-x)
    for i in range(max(-3, x), min(width+2, u)+1):
        num = y*length + (i-x)*(v-y)
        j = (1 if num >= 0 else -1)*((2*abs(num)+length)//(2*length))
        yield (j, i) if swap else (i, j)


def same(data, color):
    if not color[3]:
        return data[..., 3] == 0
    return (data == color).all(axis=-1)


def flood(data, x, y):
    h, w = data.shape[:2]
    mask = np.zeros((h, w), bool)
    if not 0 <= x < w or not 0 <= y < h:
        return mask
    free = same(data, data[y, x])
    stack = [(x, y)]
    while stack:
        x, y = stack.pop()
        if not free[y, x]:
            continue
        left = np.flatnonzero(~free[y, :x])
        right = np.flatnonzero(~free[y, x:])
        a = left[-1]+1 if left.size else 0
        b = right[0]+x if right.size else w
        free[y, a:b] = False
        mask[y, a:b] = True
        for row in (y-1, y+1):
            if 0 <= row < h:
                strip = free[row, a:b]
                stack.extend((i+a, row) for i in np.flatnonzero(strip & ~np.r_[False, strip[:-1]]))
    return mask


def mapped(doc, op):
    indexed = "indices" in op
    rows = op["indices" if indexed else "rows"]
    palette = lookup(doc, op["palette"]) if "palette" in op else None
    if "expectedPaletteHash" in op and op["expectedPaletteHash"] != palette_hash(palette):
        raise Problem("EXTERNAL_MODIFICATION", "パレットの内容が変わりました", 6)
    entries = palette["colors"] if palette else []
    names = {e["name"]: i for i, e in enumerate(entries) if e["name"]}
    bad = clashes(entries)

    def registered(i):
        if i in bad:
            raise Problem("INVALID_INDEX", f"{i} 番は使えない色です（{bad[i]}）")
        return entries[i]["color"]

    for y, row in enumerate(rows):
        if len(row) != len(rows[0]):
            raise Problem("INVALID_MAP", "行幅が不一致です")
        for x, key in enumerate(row):
            if key == op.get("skip"):
                continue
            if indexed:
                if key >= len(entries):
                    raise Problem("INVALID_INDEX", str(key))
                color = registered(key)
            else:
                if key not in op["colors"]:
                    raise Problem("INVALID_MAP", key)
                value = op["colors"][key]
                color = registered(names[value]) if value in names else value
            yield dict(x=x+op.get("x", 0), y=y+op.get("y", 0), color=color)


def paint(doc, op, ctx, data):
    out = data.copy()
    kind = op["type"]
    h, w = data.shape[:2]
    radius = op.get("size", 1)//2
    mask = np.zeros((h, w), bool)
    if kind in ("ReplaceColor", "ReplaceColors"):
        area = region(data, op.get("rect"))
        for item in op.get("replacements", [op]):
            matches = same(data[area], rgba(item["from"]))
            if matches.any():
                write(doc, op, ctx, out[area], matches, rgba(item["to"]))
        return out
    if kind == "Fill":
        mask = flood(data, op["x"], op["y"])
    elif kind in ("Line", "Stroke", "Erase"):
        points = ([(op["x1"], op["y1"]), (op["x2"], op["y2"])] if kind == "Line"
                  else [(p["x"], p["y"]) for p in op["points"]])
        for a, b in zip(points, points[1:] or points):
            for x, y in line(a, b, w, h):
                if x+radius >= 0 and y+radius >= 0:
                    mask[max(0, y-radius):y+radius+1, max(0, x-radius):x+radius+1] = True
    elif kind in ("Rectangle", "Ellipse"):
        l, t, dx, dy = (op[k] for k in ("x", "y", "width", "height"))
        yy, xx = np.ogrid[-radius:h+radius, -radius:w+radius]

        def inside(x, y):
            if kind == "Ellipse":
                return ((2*(x-l)+1-dx)/dx)**2 + ((2*(y-t)+1-dy)/dy)**2 <= 1
            return (x >= l) & (x < l+dx) & (y >= t) & (y < t+dy)

        shape = inside(xx, yy)
        if op["filled"]:
            mask = shape[radius:radius+h, radius:radius+w]
        else:
            shape &= ~(inside(xx-1, yy) & inside(xx+1, yy) & inside(xx, yy-1) & inside(xx, yy+1))
            for y, x in np.ndindex(radius*2+1, radius*2+1):
                mask |= shape[y:y+h, x:x+w]
    elif kind == "Gradient":
        rect = op["rect"]
        x, y = rect["x"], rect["y"]
        dx, dy = rect["width"], rect["height"]
        a, b = rgba(op["startColor"]).astype(float), rgba(op["endColor"])
        for j in range(max(0, y), min(h, y+dy)):
            xs = np.arange(max(0, x), min(w, x+dx))
            if not xs.size:
                continue
            ratio = ((xs-x)/max(1, dx-1) if op["axis"] == "X" else
                     np.full(xs.size, (j-y)/max(1, dy-1)))
            values = np.floor(a+(b-a)*ratio[:, None]+.5).astype(np.uint8)
            for row in ([j, h-1-j] if op.get("mirrorY") else [j]):
                out[row, xs] = values
                if op.get("mirrorX"):
                    right = xs > w-1-xs
                    out[row, w-1-xs] = values
                    out[row, xs[right]] = values[right]
                mask[row, xs] = True
        if op.get("mirrorX"):
            mask |= mask[:, ::-1]
    else:
        points = mapped(doc, op) if kind.startswith("Draw") else op.get("pixels", [op])
        for p in points:
            color = rgba(p["color"])
            for x in ([p["x"], w-1-p["x"]] if op.get("mirrorX") else [p["x"]]):
                for y in ([p["y"], h-1-p["y"]] if op.get("mirrorY") else [p["y"]]):
                    if 0 <= x < w and 0 <= y < h:
                        mask[y, x] = True
                        out[y, x] = color
    if op.get("mirrorX"):
        mask |= mask[:, ::-1]
    if op.get("mirrorY"):
        mask |= mask[::-1]
    if kind == "Erase":
        out[mask] = 0
    elif mask.any():
        value = rgba(op["color"]) if "color" in op and kind != "SetPixel" else out[mask]
        if op.get("blend"):
            value = over(value, data[mask])
        out[mask] = restrict(doc, op, value, ctx)
    return out


def region(data, rect):
    if not rect:
        return np.s_[:, :]
    x, y, w, h = (rect[k] for k in ("x", "y", "width", "height"))
    if min(x, y) < 0 or x+w > data.shape[1] or y+h > data.shape[0]:
        raise Problem("OUT_OF_BOUNDS", "コピー元・選択範囲が画像外です")
    return np.s_[y:y+h, x:x+w]


def paste(doc, op, ctx, data):
    kind = op["type"]
    buffers = ctx.setdefault("buffers", {})
    rect = op.get("rect")
    area = region(data, rect)
    value = data[area]
    if kind == "CopyRegion":
        buffers[op["buffer"]] = value.copy()
        return data
    out = data.copy()
    if kind in ("MoveRegion", "ClearRegion", "RotateRegion"):
        out[area] = 0
    if kind == "ClearRegion":
        return out
    if kind == "FlipRegion":
        value = np.flip(value, 1 if op["axis"] == "X" else 0)
    elif kind == "RotateRegion":
        value = np.rot90(value, op["degrees"]//90)
        if not rect:
            return value.copy()
    elif kind == "PasteRegion":
        if op["buffer"] not in buffers:
            raise Problem("BUFFER_NOT_FOUND", op["buffer"])
        value = buffers[op["buffer"]]
        if op.get("flipX"):
            value = value[:, ::-1]
        if op.get("flipY"):
            value = value[::-1]
    elif "sourceImage" in op:
        source = op.get("sourceSprite", doc.target)
        images = doc.images if source == doc.target else ctx["sources"][source].images
        if op["sourceImage"] not in images:
            raise Problem("IMAGE_NOT_FOUND", op["sourceImage"])
        src = images[op["sourceImage"]]
        value = src[region(src, op["sourceRect"])]
    x, y = (op.get(k, (rect or {}).get(k, 0)) for k in ("x", "y"))
    h, w = value.shape[:2]
    a, b = max(0, x), max(0, y)
    r, t = min(data.shape[1], x+w), min(data.shape[0], y+h)
    if a < r and b < t:
        write(doc, op, ctx, out, np.s_[b:t, a:r], value[b-y:t-y, a-x:r-x])
    return out
