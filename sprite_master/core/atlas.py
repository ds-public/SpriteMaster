"""回転なし MaxRects とクランプ外周。座標は左上基準、右端・下端を含まない。"""

import numpy as np

from .model import Problem

# 作業領域の幅を試す回数の上限。処理時間を抑えつつ、面積の下限が小さい幅から試す。
TRIALS = 24


def limits(project):
    cfg = project.get("limits", {})
    side = cfg.get("maxAtlasDimension", 2048)
    read = cfg.get("maxAtlasReadDimension", 16384)
    if not 16 <= side <= read:
        raise Problem("INVALID_ATLAS_LIMITS", "読込上限は出力上限以上にしてください")
    return side, read


def split(free, box):
    """占有領域と重なる空き矩形を分け、他に完全に含まれるものを除く。"""
    x, y, r, b = box
    kept, pieces = [], {}
    for a, c, d, e in free:
        if d <= x or b <= c or r <= a or e <= y:
            kept.append((a, c, d, e))
            continue
        if c < y:
            pieces[a, c, d, y] = None
        if b < e:
            pieces[a, b, d, e] = None
        if a < x:
            pieces[a, c, x, e] = None
        if r < d:
            pieces[r, c, d, e] = None

    # 分割前から残る矩形は、もともと互いに含まれず、小さくなった断片にも含まれない。
    def covered(p):
        return any(q != p and q[0] <= p[0] and q[1] <= p[1] and q[2] >= p[2] and q[3] >= p[3]
                   for q in (*kept, *pieces))
    return kept+[p for p in pieces if p not in kept and not covered(p)]


def short_side(free, w, h):
    """Best Short Side Fit。残りの短い方が小さい空き矩形を選ぶ。"""
    best = None
    for x, y, r, b in free:
        dx, dy = r-x-w, b-y-h
        if min(dx, dy) >= 0:
            key = min(dx, dy), max(dx, dy), y, x
            best = key if best is None or key < best else best
    return best and (best[3], best[2])


def lowest(free, w, h):
    """下端が最も上に来る位置を選び、使用高さの増加を抑える。"""
    best = None
    for x, y, r, b in free:
        if r-x >= w and b-y >= h:
            key = y+h, x
            best = key if best is None or key < best else best
    return best and (best[1], best[0]-h)


def place(sizes, width, height, choose, step=lambda name: None):
    """全件の左上座標と使用寸法を返す。置けない画像があれば、その名前を返す。"""
    free = [(0, 0, width, height)]
    spots = {}
    right = bottom = 0
    for k, w, h in sizes:
        step(k)
        spot = choose(free, w, h)
        if spot is None:
            return k
        x, y = spots[k] = spot
        right, bottom = max(right, x+w), max(bottom, y+h)
        free = split(free, (x, y, x+w, y+h))
    return spots, right, bottom


def arrange(sizes, side, power, step):
    """作業領域の幅を変えて試し、最終寸法の面積が最小の配置を選ぶ。sizes は面積の大きい順。"""
    def align(n):
        return 1 << (n-1).bit_length() if power else (n+7)//8*8

    area = sum(w*h for _, w, h in sizes)
    widest, tallest = (max(s[i] for s in sizes) for i in (1, 2))
    # 上限いっぱいの領域での配置を基準とし、これより大きい結果や、これで収まる入力の失敗を避ける。
    base = place(sizes, side, side, short_side, step)
    best = None if isinstance(base, str) else (align(base[1])*align(base[2]), align(base[1]), align(base[2]), base[0])
    widths = [1 << i for i in range(side.bit_length())] if power else range(8, side+1, 8)
    trials = []
    for width in widths:
        if width < widest:
            continue
        height = align(max(tallest, -(-area//width)))
        # 画像自体が細長い場合を除き、縦横比が 2 を超える領域は試さない。
        if height <= side and width <= max(align(widest), 2*height) and height <= max(align(tallest), 2*width):
            trials.append((width*height, max(width, height), width))
    tall = sorted(sizes, key=lambda s: (-s[2], -s[1], s[0]))
    for bound, _, width in sorted(trials)[:TRIALS]:
        if best and bound > best[0]:
            break
        step(f"幅 {width}")
        for order, choose in ((tall, lowest), (sizes, short_side)):
            result = place(order, width, side, choose)
            if isinstance(result, str):
                continue
            spots, w, h = result[0], align(result[1]), align(result[2])
            # 同面積なら正方形に近い方を選ぶ。
            if best is None or (w*h, max(w, h)) < (best[0], max(best[1:3])):
                best = w*h, w, h, spots
    return best or base


def pack(target, images, project, mode, warnings, progress=lambda *args: None):
    limit, _ = limits(project)
    power = mode == "PowerOfTwo"
    single = len(images) == 1
    side = limit if single else (1 << (limit.bit_length()-1) if power else limit//8*8)
    border = 0 if single else 2
    sizes = [(k, v.shape[1]+border, v.shape[0]+border) for k, v in images.items()]
    sizes.sort(key=lambda s: (-s[1]*s[2], -max(s[1:]), -s[1], s[0]))
    area = sum(w*h for _, w, h in sizes)

    def abort(reason, names):
        largest = [dict(image=k, width=w-border, height=h-border, paddedWidth=w, paddedHeight=h)
                   for k, w, h in sizes[:3]]
        value = dict(target=target, reason=reason, limit=limit, usableSide=side, imageCount=len(images),
                     occupiedArea=area, capacity=side*side, largest=largest, affectedImages=names)
        msg = f"{target}　{reason}　上限 {limit}　{names}"
        warnings.append(dict(code="ATLAS_SIZE_EXCEEDED", message=msg, value=value))
        raise Problem("EXPORT_ABORTED", msg)

    if not sizes:
        warnings.append(dict(code="ATLAS_NO_IMAGES", message=target))
        raise Problem("EXPORT_ABORTED", "アトラス対象がありません")
    oversized = [k for k, w, h in sizes if max(w, h) > side]
    if oversized:
        abort("ImageTooLarge", oversized)
    if area > side*side:
        abort("AreaExceeded", [])
    if single:
        name, width, height = sizes[0]
        progress("Pack", name)
        rects = [dict(image=name, x=0, y=0, width=width, height=height)]
        return images[name], dict(type="SpriteAtlas", formatVersion=1, sizeMode=mode, mipmaps=False, rects=rects)
    found = arrange(sizes, side, power, lambda detail: progress("Pack", detail))
    if isinstance(found, str):
        abort("PackingFailed", [found])
    _, width, height, spots = found
    rects = [dict(image=k, x=spots[k][0]+1, y=spots[k][1]+1, width=w-2, height=h-2) for k, w, h in sizes]
    result = np.zeros((height, width, 4), np.uint8)
    for row in rects:
        x, y = row["x"]-1, row["y"]-1
        result[y:y+row["height"]+2, x:x+row["width"]+2] = np.pad(
            images[row["image"]], ((1, 1), (1, 1), (0, 0)), mode="edge")
    return result, dict(type="SpriteAtlas", formatVersion=1, sizeMode=mode, mipmaps=False, rects=rects)


def unpack(pixels, table):
    height, width = pixels.shape[:2]
    rects = table["rects"]
    if len(rects) == 1:
        row = rects[0]
        if (row["x"], row["y"], row["width"], row["height"]) == (0, 0, width, height):
            return {row["image"]: pixels}
    result = {}
    occupied = []
    seen = set()
    for row in rects:
        name = row["image"]
        x, y = row["x"]-1, row["y"]-1
        r, b = x+row["width"]+2, y+row["height"]+2
        if (name.lower() in seen or x < 0 or y < 0 or r > width or b > height or
                any(x < c and r > a and y < d and b > z for a, z, c, d in occupied)):
            raise Problem("INVALID_ATLAS", name)
        seen.add(name.lower())
        occupied.append((x, y, r, b))
        block = pixels[y:b, x:r]
        if not (np.array_equal(block[0], block[1]) and np.array_equal(block[-1], block[-2])
                and np.array_equal(block[:, 0], block[:, 1]) and np.array_equal(block[:, -1], block[:, -2])):
            raise Problem("INVALID_ATLAS", f"{name} 外周が一致しません")
        result[name] = block[1:-1, 1:-1]
    return result
