"""画像の識別、寸法と編集ロックを描画ツール間で共有する。"""

from dataclasses import replace
import re

import numpy as np

from .model import Problem
from .painting import paint, paste
from .palettes import COMMON, restrict, rgba, update

PALETTE_OPS = COMMON + ["ExtractPalette", "SetPaletteBinding", "RemovePaletteBinding"]
REGIONS = "CopyRegion PasteRegion MoveRegion ClearRegion FlipRegion RotateRegion CopyFromImage CopyFromSprite".split()
IMAGE_OPS = PALETTE_OPS + REGIONS + """CreateImage ImportImage DuplicateImage RenameImage
DeleteImage ResizeImage ResizeCanvas ClearImage SetPixels DrawPixelMap DrawIndexedMap Stroke
Erase Line Rectangle Ellipse Fill ReplaceColor ReplaceColors Gradient QuantizeImage""".split()


def dimensions(doc, w, h):
    for key, value in zip(("maxImageWidth", "maxImageHeight"), (w, h)):
        if value < 8 or value % 8 or value > doc.project.get("limits", {}).get(key, 2048):
            raise Problem("INVALID_SIZE", "各辺は 8 の倍数で上限以内にしてください")


def resize(doc, op, src):
    h, w = src.shape[:2]
    mode = op.get("mode", "Resize" if op["type"] == "ResizeImage" else "Pad")
    extra = 0 if mode == "Crop" else 7
    width = op.get("width", (w+extra)//8*8)
    height = op.get("height", (h+extra)//8*8)
    dimensions(doc, width, height)
    if mode == "Resize":
        x = (np.arange(width)+.5)*w/width
        y = (np.arange(height)+.5)*h/height
        if op.get("filter") != "Bilinear":
            return src[y.astype(int)[:, None], x.astype(int)]
        x, y = np.clip(x-.5, 0, w-1), np.clip(y-.5, 0, h-1)
        ix, iy = x.astype(int), y.astype(int)
        out = np.empty((height, width, 4), np.uint8)
        for j in range(height):
            rows = src[[iy[j], min(h-1, iy[j]+1)]].astype(float)
            rows[..., :3] *= rows[..., 3:]
            row = rows[0]+(rows[1]-rows[0])*(y[j]-iy[j])
            value = row[ix]+(row[np.minimum(w-1, ix+1)]-row[ix])*(x-ix)[:, None]
            np.divide(value[:, :3], value[:, 3:], out=value[:, :3], where=value[:, 3:] > 0)
            out[j] = np.floor(value+.5)
        return out
    if op["type"] == "ImportImage" and (
            mode == "Pad" and (width < w or height < h) or
            mode == "Crop" and (width > w or height > h)):
        raise Problem("INVALID_SIZE", "余白追加・切り抜きの寸法が不正です")
    align = op.get("align", "Center")
    x = 0 if "Left" in align else width-w if "Right" in align else (width-w)//2
    y = 0 if "Top" in align else height-h if "Bottom" in align else (height-h)//2
    out = np.zeros((height, width, 4), np.uint8)
    a, b = max(0, x), max(0, y)
    u, v = min(width, w+x), min(height, h+y)
    out[b:v, a:u] = src[b-y:v-y, a-x:u-x]
    return out


def change(doc, op, ctx):
    kind, name = op["type"], op.get("image")
    if kind in PALETTE_OPS:
        return update(doc, op, ctx)
    if op.get("allImages"):
        for key in doc.images:
            doc, _ = change(doc, dict(op, image=key, allImages=False), ctx)
        return doc, False
    images = doc.images.copy()
    old = images.get(name)
    if not name or not re.fullmatch("[A-Za-z0-9_-]+", name):
        raise Problem("INVALID_NAME", "画像名を指定してください")
    if old is None and kind not in ("CreateImage", "ImportImage"):
        raise Problem("IMAGE_NOT_FOUND", name)
    if kind not in ("CopyRegion", "DuplicateImage", "RenameImage") and name in doc.locks.get("images", []):
        raise Problem("IMAGE_LOCKED", name, 5)
    confirm = False
    if kind in ("DuplicateImage", "RenameImage"):
        new = op["newName"]
        if not re.fullmatch("[A-Za-z0-9_-]+", new) or new.lower() in {k.lower() for k in images}:
            raise Problem("INVALID_NAME", new)
        images[new] = old
        if kind == "RenameImage":
            del images[name]
            elements = [dict(e, image=new) if e["image"] == name else e for e in doc.elements]
            editor = doc.editor
            if name in doc.locks.get("images", ()):
                names = [new if n == name else n for n in doc.locks["images"]]
                editor = dict(editor, locks=dict(doc.locks, images=names))
            doc = replace(doc, editor=editor, definition=dict(doc.definition, elements=elements),
                          images=images, identities=doc.identities | {new: doc.identities[name]})
        return replace(doc, images=images).check(), False
    if kind == "DeleteImage":
        if any(e["image"] == name for e in doc.elements):
            raise Problem("IMAGE_IN_USE", name)
        del images[name]
        return replace(doc, images=images), True
    if kind in ("CreateImage", "ClearImage"):
        if kind == "CreateImage":
            if old is not None:
                raise Problem("ALREADY_EXISTS", name)
            dimensions(doc, op["width"], op["height"])
            shape = op["height"], op["width"], 4
        else:
            shape = old.shape
        value = rgba(op.get("color", "#00000000"))
        data = np.full(shape, restrict(doc, op, value, ctx), np.uint8)
    elif kind == "ImportImage":
        confirm = old is not None
        data = restrict(doc, op, resize(doc, op, ctx["imports"][op["source"]]), ctx)
    elif kind in ("ResizeImage", "ResizeCanvas"):
        data = resize(doc, op, old)
    elif kind == "QuantizeImage":
        data = restrict(doc, op, old, ctx)
    elif kind in REGIONS:
        data = paste(doc, op, ctx, old)
    else:
        data = paint(doc, op, ctx, old)
    dimensions(doc, data.shape[1], data.shape[0])
    data.flags.writeable = False
    images[name] = data
    return replace(doc, images=images).check(), confirm
