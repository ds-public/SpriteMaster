"""パレットの論理検査と透明区分を維持する減色。"""

from collections import Counter
from copy import deepcopy
from dataclasses import replace
import hashlib
import re

import numpy as np

from .colors import VERSION, canonical, hex_color, rgba, transparent, valid
from .model import Problem, described

COMMON = """CreatePalette DuplicatePalette RenamePalette SetPaletteName SetPaletteMemo DeletePalette ImportPalette
ExportPalette SetPaletteLimit AddPaletteColor SetPaletteColor RenamePaletteColor
RemovePaletteColor ReorderPaletteColor""".split()
LIMITS = (4, 16, 64, 256)
CLEAR = "#00000000"
WEIGHTS = np.array([2, 4, 1, 4])


def palette_hash(palette):
    sha = hashlib.sha256(palette["maxColors"].to_bytes(2, "big"))
    for entry in palette["colors"]:
        name = entry["name"].encode()
        sha.update(len(name).to_bytes(8, "big") + name + rgba(entry["color"]).tobytes())
    return "sha256:" + sha.hexdigest()


def colors(images):
    counts = Counter()
    for image in images:
        pixels = image.copy()
        pixels[pixels[..., 3] == 0] = 0
        values, indices, totals = np.unique(pixels.view("u4"), return_index=True,
                                            return_counts=True)
        for i in indices.argsort():
            counts[hex_color(values[i:i+1].view("u1"))] += int(totals[i])
    return [dict(color=c, count=n) for c, n in counts.most_common()]


def complete(palette, grow=False):
    """0 番を完全透明、空きを無名の完全透明で埋め、色の数を上限と同じにした複製を返す。

    色の数が上限より少ない定義と、0 番が透明でない以前の定義を受け入れる。grow は読み込み用で、
    0 番を加えてあふれるときに上限を 1 段上げ、色を残す。256 色では最後の色を外すしかない。
    """
    limit = palette["maxColors"]
    # 色と同じ形の名前は、無名の色を指す表記と区別できない。以前の定義にあれば外す
    entries = [dict(name="" if grow and valid(e["name"]) else named(e["name"], canonical(e["color"])),
                    color=canonical(e["color"])) for e in palette["colors"]]
    first = next((i for i, e in enumerate(entries) if transparent(e["color"])), None)
    head = dict(name="", color=CLEAR) if first is None else dict(entries.pop(first), color=CLEAR)
    entries.insert(0, head)
    if grow and len(entries) > limit:
        limit = next((n for n in LIMITS if n >= len(entries)), LIMITS[-1])
        entries = entries[:limit]
    entries += [dict(name="", color=CLEAR) for _ in range(limit-len(entries))]
    return palette | dict(maxColors=limit, colors=entries)


def adjustment(source, palette):
    """読み込みで上限か色が変わったときの説明。source は complete に渡す前の定義。"""
    if source["maxColors"] != palette["maxColors"]:
        return f"0 番を透明色にするため、上限を {source['maxColors']} 色から {palette['maxColors']} 色に上げました"
    left = source["colors"]
    if len(left) == LIMITS[-1] and not any(transparent(e["color"]) for e in left):
        return f"0 番を透明色にするため、最後の色 {canonical(left[-1]['color'])} を外しました"


def clashes(entries):
    """使えない色の番号と理由。0 番以外の透明色と、前にある色と同じ色は使えない。"""
    found, result = {}, {}
    for i, e in enumerate(entries):
        if i and transparent(e["color"]):
            result[i] = "透明色は 0 番だけが使えます"
        elif e["color"] in found:
            result[i] = f"{found[e['color']]} 番と同じ色です"
        else:
            found[e["color"]] = i
    return result


def usable(palette):
    """使える色の一覧。無名の色には #AARRGGBB を名前として付ける。"""
    bad = clashes(palette["colors"])
    return [dict(index=i, name=e["name"] or e["color"], color=e["color"])
            for i, e in enumerate(palette["colors"]) if i not in bad]


def extracted(image, limit):
    """画像の使用色で作る登録色と、入りきらない色の数。"""
    found = [e["color"] for e in colors([image]) if not transparent(e["color"])]
    return [dict(name="", color=c) for c in [CLEAR, *found[:limit-1]]], max(0, len(found)-limit+1)


def titled(palette, name=None, memo=None):
    """画面に示す名前と説明を替えた複製。None は変えず、空なら項目ごとなくす。"""
    return described(palette, None if name is None else name.strip(), memo)


def title(key, palette):
    """パレット、アニメーション、挙動の、画面に示す名前。名前がなければ ID（ファイル名の本体）を示す。"""
    return (palette or {}).get("name", "").strip() or key


def full_title(key, palette):
    """診断に示す名前。ファイルを特定できるように ID も添える。"""
    name = title(key, palette)
    return key if name == key else f"{name}（{key}）"


def titles(palettes):
    """ID と画面に示す名前の対応を、名前の順に返す。同じ名前が並ぶときは ID を添えて区別する。"""
    names = {key: title(key, p) for key, p in palettes.items()}
    count = Counter(names.values())
    names = {key: name if count[name] == 1 else f"{name}（{key}）" for key, name in names.items()}
    return dict(sorted(names.items(), key=lambda item: (item[1].casefold(), item[0])))


def validate(palettes):
    if len(palettes) > 256 or len({n.lower() for n in palettes}) != len(palettes):
        raise Problem("INVALID_PALETTE", "パレット名重複または 256 セット超過")
    for name, palette in palettes.items():
        if not re.fullmatch("[A-Za-z0-9_-]+", name):
            raise Problem("INVALID_NAME", name)
        entries, shown = palette["colors"], full_title(name, palette)
        if len(entries) != palette["maxColors"]:
            raise Problem("LIMIT_EXCEEDED", f"{shown} は {len(entries)} 色です。0 番の透明色を含めて {palette['maxColors']} 色にしてください")
        if entries[0]["color"] != CLEAR:
            raise Problem("INVALID_PALETTE", f"{shown} の 0 番は {CLEAR} に固定されています")
        names = [e["name"] for e in entries if e["name"]]
        if len(names) != len(set(names)):
            raise Problem("INVALID_PALETTE", f"{shown} に同じ色名があります。別の名前にしてください")
        for text in names:
            if not text.strip() or valid(text):
                raise Problem("INVALID_PALETTE", f"{shown} の色名「{text}」は使えません。空白だけの名前と、#AARRGGBB の形は指定できません")
    return palettes


def lookup(doc, name):
    if name not in doc.palettes:
        raise Problem("PALETTE_NOT_FOUND", str(name))
    return doc.palettes[name]


def rename_ref(editor, old, new):
    if editor.get("palette", {}).get("name") == old:
        return editor | {"palette": editor["palette"] | {"name": new}}
    return editor


def named(text, color):
    """自分の色を表す名前は、無名として扱う。"""
    return "" if valid(text) and canonical(text) == color else text


def position(entries, op):
    """操作の対象の番号。色名、無名の色を指す #AARRGGBB、番号（colorIndex）で指定できる。"""
    if "colorIndex" in op:
        if op["colorIndex"] >= len(entries):
            raise Problem("INVALID_INDEX", str(op["colorIndex"]))
        return op["colorIndex"]
    key = canonical(op["name"]) if valid(op["name"]) else op["name"]
    found = next((i for i, e in enumerate(entries) if (e["name"] or e["color"]) == key), None)
    if found is None:
        raise Problem("COLOR_NOT_FOUND", op["name"])
    return found


def update(doc, op, ctx):
    kind, name = op["type"], op.get("palette")
    editor, project = doc.editor.copy(), doc.project
    palettes = doc.palettes.copy()
    if kind == "RemovePaletteBinding":
        editor.pop("palette", None)
    elif kind == "SetPaletteBinding":
        lookup(doc, name)
        editor["palette"] = dict(name=name, mode=op.get("mode", "None"),
                                 dithering=op.get("dithering", "None"))
    elif kind in ("CreatePalette", "ImportPalette", "ExtractPalette"):
        if name in palettes:
            raise Problem("ALREADY_EXISTS", name)
        if kind == "ImportPalette":
            palettes[name] = titled(ctx["imports"][op["source"]], op.get("name"), op.get("memo"))
        else:
            limit = op["maxColors"]
            entries = op.get("colors", [])
            if kind == "ExtractPalette":
                if op.get("image") not in doc.images:
                    raise Problem("IMAGE_NOT_FOUND", "抽出元の画像が必要です")
                entries, omitted = extracted(doc.images[op["image"]], limit)
                if omitted:
                    ctx.setdefault("warnings", []).append(f"{omitted} 色を省略しました")
            palettes[name] = titled(complete(dict(type="Palette", formatVersion=VERSION, maxColors=limit, colors=entries)),
                                    op.get("name"), op.get("memo"))
    else:
        palette = palettes[name] = deepcopy(lookup(doc, name))
        entries = palette["colors"]
        if kind in ("RenamePalette", "DuplicatePalette"):
            new = op["newName"]
            if new.lower() in {k.lower() for k in palettes}:
                raise Problem("ALREADY_EXISTS", new)
            # 複製で名前を省くと、元と区別できるように名前なしにする
            palettes[new] = titled(palette, op.get("name", "" if kind == "DuplicatePalette" else None), op.get("memo"))
            if kind == "RenamePalette":
                del palettes[name]
                editor = rename_ref(editor, name, new)
                if project.get("defaults", {}).get("palette") == name:
                    project = project | {"defaults": project["defaults"] | {"palette": new}}
                ctx.setdefault("renames", []).append((name, new))
        elif kind == "SetPaletteName":
            palettes[name] = titled(palette, op["name"])
        elif kind == "SetPaletteMemo":
            palettes[name] = titled(palette, memo=op["memo"])
        elif kind == "DeletePalette":
            if editor.get("palette", {}).get("name") == name or project.get("defaults", {}).get("palette") == name:
                raise Problem("PALETTE_IN_USE", f"{title(name, palette)} は使用中です")
            ctx.setdefault("deleted", set()).add(name)
            del palettes[name]
        elif kind == "ExportPalette":
            ctx.setdefault("exports", []).append((op["output"], palette))
        elif kind == "SetPaletteLimit":
            limit = op["maxColors"]
            left = [i for i, e in enumerate(entries) if i >= limit and e != dict(name="", color=CLEAR)]
            if left:
                raise Problem("LIMIT_EXCEEDED", f"{limit} 色に減らすと {len(left)} 色が外れます。"
                              f"先に {left[0]} 番以降の色を削除するか、{limit-1} 番までに移してください")
            palettes[name] = complete(palette | dict(maxColors=limit, colors=entries[:limit]))
        elif kind == "AddPaletteColor":
            if op["color"] in [e["color"] for e in entries]:
                raise Problem("INVALID_PALETTE", f"{op['color']} は登録済みです")
            free = next((e for e in entries[1:] if e == dict(name="", color=CLEAR)), None)
            if free is None:
                raise Problem("LIMIT_EXCEEDED", f"{full_title(name, palette)} に空きがありません")
            free.update(color=op["color"], name=named(op.get("name", ""), op["color"]))
        else:
            i = position(entries, op)
            if not i and kind != "RenamePaletteColor":
                raise Problem("INVALID_INDEX", "0 番の透明色は変更できません")
            entry = entries[i]
            if kind == "SetPaletteColor":
                entry["color"] = op["color"]
            elif kind == "RenamePaletteColor":
                entry["name"] = named(op["newName"], entry["color"])
            elif kind == "RemovePaletteColor":
                entry.update(name="", color=CLEAR)
            else:
                j = op["index"]
                if not 0 < j < len(entries):
                    raise Problem("INVALID_INDEX", str(j))
                entries[i], entries[j] = entries[j], entry
    return replace(doc, palettes=validate(palettes), editor=editor, project=project), kind == "DeletePalette"


def restrict(doc, op, pixels, ctx):
    quantize = op["type"] == "QuantizeImage"
    mode = "Nearest" if quantize else doc.binding["mode"]
    if mode == "None" or not pixels.size:
        return pixels
    name = op["palette"] if quantize else doc.binding["name"]
    # 透明色は 0 番に必ずあるため、近似の候補は透明でない色だけにする
    table = np.array([rgba(e["color"]) for e in usable(lookup(doc, name))[1:]], dtype=float).reshape(-1, 4)
    method = op.get("dithering", doc.binding["dithering"]) if op["type"] in ("QuantizeImage", "ImportImage") else "None"
    result = pixels.copy()
    data = result.reshape(-1, 4)
    transparent = data[:, 3] == 0
    warnings = ctx.setdefault("warnings", [])
    if mode == "Nearest":
        data[transparent] = 0
    if not len(table):
        if not transparent.all():
            warnings.append("不透明・半透明の候補がありません")
        return result
    if method == "FloydSteinberg" and mode == "Nearest":
        work = result.astype(float)
        h, w = result.shape[:2]
        for y, x in np.ndindex(h, w):
            if not result[y, x, 3]:
                continue
            value = work[y, x]
            nearest = table[np.argmin(((table-value)**2 @ WEIGHTS))]
            result[y, x] = nearest
            for dx, dy, weight in ((1, 0, 7), (-1, 1, 3), (0, 1, 5), (1, 1, 1)):
                if 0 <= x+dx < w and y+dy < h and result[y+dy, x+dx, 3]:
                    work[y+dy, x+dx] += (value-nearest) * (weight/16)
        return result
    ranks = np.array([[0]])
    if method.startswith("Bayer"):
        while len(ranks) < int(method[5]):
            ranks = np.tile(ranks*4, (2, 2)) + np.kron([[0, 2], [3, 1]], np.ones_like(ranks))
    for start in range(0, len(data), 4096):
        idx = np.flatnonzero(~transparent[start:start+4096]) + start
        values = data[idx].astype(float)
        distances = (values[:, None] - table)**2 @ WEIGHTS
        if mode == "Warning":
            if distances.min(axis=1).any():
                warnings.append("パレット外の色を使用しています")
                break
        elif len(ranks) == 1 or len(table) == 1:
            data[idx] = table[distances.argmin(axis=1)]
        else:
            pair = np.sort(distances.argsort(kind="stable")[:, :2], axis=1)
            a, b = table[pair[:, 0]], table[pair[:, 1]]
            ratio = ((values-a)*(b-a) @ WEIGHTS) / ((b-a)**2 @ WEIGHTS)
            y, x = divmod(idx, result.shape[1])
            threshold = (ranks[y % len(ranks), x % len(ranks)] + .5) / ranks.size
            data[idx] = np.where((ratio > threshold)[:, None], b, a)
    return result
