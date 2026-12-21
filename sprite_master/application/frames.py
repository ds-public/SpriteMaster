"""静止画、連番、シートの採取時刻と共通矩形。"""

from pathlib import Path
import numpy as np

from .preview import PLAYBACK, moment, player, query
from ..core.model import Problem
from ..core.motion import duration, evaluate
from ..core.particles import lone
from ..core.scene import union
from ..adapters.png_io import encode
from ..adapters.generations import encode as dump
from ..adapters.workspace import checked


def times(end, step, loop, include):
    if step < 1:
        raise ValueError("--step は正整数です")
    return list(range(0, end, step))+([end] if not loop or include or not end else [])


def ticks(opt, play):
    """挙動の採取時刻。--step は 1/60 秒単位で、終了時刻は --include-end-frame のときだけ含める。"""
    step = int(opt.get("step", 1))
    if step < 1:
        raise ValueError("--step は正整数です")
    start = moment(opt.get("from", 0))
    end = moment(opt["to"]) if "to" in opt else play.behavior["duration"] if play.loop else play.finish()
    if end < start:
        raise ValueError("採取範囲が逆順です")
    count = max(0, int(np.ceil((end-start)*60/step-1e-9)))
    result = [start+i*step/60 for i in range(count)]
    return result+([end] if opt.get("include-end-frame") or not result else [])


def images(doc, fmt, output, options, progress):
    opt = options.copy()
    name = opt.get("animation")
    if name and name not in doc.animations:
        raise Problem("ANIMATION_NOT_FOUND", name)
    end = duration(doc.animations[name]) if name else 0
    play = None
    if doc.particle:
        if name:
            if opt.keys() & (PLAYBACK | {"from", "to"}):
                raise ValueError("--animation と挙動の指定は併用できません")
            doc = lone(doc, name)
        else:
            if "frame" in opt:
                raise ValueError("--frame には --animation が必要です。挙動は --time で指定してください")
            if opt.keys() & ({"from", "to"} if fmt == "png" else {"time"}):
                raise ValueError("静止画は --time、連番と一覧は --from、--to で指定してください")
            play = opt["_player"] = player(doc, opt)
    elif opt.keys() & (PLAYBACK | {"from", "to"}):
        raise Problem("UNSUPPORTED_TARGET", "挙動の指定はパーティクル専用です")
    if fmt == "png":
        if opt.keys() & {"step", "columns", "include-end-frame"}:
            raise ValueError("静止画には採取間隔を指定できません")
        frame = float(opt.get("frame", 0))
        if not np.isfinite(frame) or frame < 0:
            raise ValueError("フレームが不正です")
        frames = [frame]
    else:
        if "frame" in opt or ("columns" in opt and fmt != "sheet"):
            raise ValueError("形式と時刻の指定が一致しません")
        frames = times(end, int(opt.get("step", 1)), opt.get("loop"), opt.get("include-end-frame"))
    if play:
        frames = [moment(opt.get("time", 0))] if fmt == "png" else ticks(opt, play)
    if "frame" in opt and not name:
        raise ValueError("--animation が必要です")
    columns = int(opt.get("columns", 1))
    if columns < 1:
        raise ValueError("列数は正整数です")
    if not opt.get("preview-sheet"):
        if "background" in opt or opt.get("with-background"):
            bg = opt.setdefault("background", "black")
            if bg == "transparent" or (bg.startswith("#") and not bg.upper().endswith("FF")):
                raise ValueError("背景込み出力には不透明な背景が必要です")
        elif opt.setdefault("blend-mode", "alpha") != "alpha":
            raise ValueError("加算には背景が必要です")

    def pose(t):
        return evaluate(doc, name, t, fmt == "png" and opt.get("loop")) if name else doc

    def at(t):
        return dict(opt, time=t) if play else opt

    if opt.get("area") == "bounds":
        if "rect" in opt:
            raise ValueError("Bounds と矩形の併用はできません")
        box = None
        for t in frames:
            progress("Bounds", t)
            r = query(None, pose(t), "bounds", dict(at(t), mode=opt.get("bounds-mode", "visible")))["bounds"]
            if r:
                x, y = r["x"], r["y"]
                box = union(([box] if box else [])+[(x, y, x+r["width"], y+r["height"])])
        opt["_box"] = box or (0, 0, 1, 1)
        opt["area"] = "screen"
    result = {}
    cells = []
    for i, t in enumerate(frames):
        progress("Render", t)
        pixels = query(None, pose(t), "sample", at(t))
        if fmt == "png":
            return {output.name: encode(pixels)}
        if fmt == "sequence":
            # 挙動の時刻は小数になるため、ファイル名は採取順の番号とする。
            label = f"{play.behavior['id']}_{i:06d}" if play else f"{name or Path(doc.target).name}_{t:06d}"
            result[label+".png"] = encode(pixels)
            continue
        h, w = pixels.shape[:2]
        if i == 0:
            height = h*((len(frames)+columns-1)//columns)
            maximum = doc.project.get("limits", {}).get("maxSheetDimension", 16384)
            if max(height, w*columns) > maximum:
                raise Problem("LIMIT_EXCEEDED", "シート寸法が上限を超えています")
            sheet = np.zeros((height, w*columns, 4), np.uint8)
        x, y = i % columns*w, i//columns*h
        sheet[y:y+h, x:x+w] = pixels
        cells.append((dict(frame=i, time=round(t, 6)) if play else dict(frame=t)) | dict(x=x, y=y, width=w, height=h))
    if fmt == "sheet":
        result[output.name] = encode(sheet)
        if not opt.get("preview-sheet"):
            metadata = dump(dict(type="SpriteSheet", formatVersion=1, image=output.name, frameWidth=w,
                                 frameHeight=h, columns=columns, frames=cells))
            checked(metadata, "SpriteSheet")
            result[output.stem+".json"] = metadata
    return result
