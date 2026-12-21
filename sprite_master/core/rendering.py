"""左下配置の等倍 RGBA 描画。素材の透明 RGB は保持する。"""

from threading import Lock

import numpy as np

from .model import Problem
from .particle_scene import CHUNK, ParticleScene, stack
from .scene import sample, union


def render(pixels, width, height, limit):
    if min(width, height) < 1 or max(width, height) > limit:
        raise Problem("LIMIT_EXCEEDED", "画面寸法が上限外です")
    result = np.zeros((height, width, 4), dtype=np.uint8)
    # 両配列の行は上から下。下辺を合わせてから画面で切り取る。
    h, w = min(height, pixels.shape[0]), min(width, pixels.shape[1])
    region = result[-h:, :w]
    region[:] = pixels[-h:, :w]
    region[region[:, :, 3] == 0] = 0
    return result

# 同時に 1 帯だけ作業する。入出力を除き座標・補間・一時配列を含めて見積もる。
_WORK = Lock()
BUDGET = 128 * 1024 * 1024
# 粒子を描く帯の高さ。中間配列が CPU キャッシュに収まる大きさを実測で選んだ。
STRIP = 128


def _layer(dest, item, x, y, linear, opacity, blend, factor, additive):
    x0, y0, x1, y1 = item.box
    h, w = dest.shape[:2]
    a, b = max(x, x0), min(x+w, x1)
    c, d = max(y, y0), min(y+h, y1)
    if a >= b or c >= d:
        return
    region = dest[y+h-d:y+h-c, a-x:b-x]
    u, v = item.sample_at(np.arange(b-a)[None, :] + a + .5, d - np.arange(d-c)[:, None] - .5)
    ih, iw = item.image.shape[:2]
    mask = (u >= 0) & (u < iw) & (v >= 0) & (v < ih)
    if not mask.any():
        return
    src = sample(item.image, u[mask], v[mask], linear)
    src[:, :3] = src[:, :3]*item.rgba[:3]*(1-factor) + blend*factor*src[:, 3:]
    src *= item.rgba[3]*opacity
    if additive:
        region[mask] += src
    else:
        region[mask] = src + region[mask]*(1-src[:, 3:])


def _paint(scene, box, start, end, linear, opacity, blend, factor, additive, background):
    x, _, right, top = box
    group = scene.doc.definition.get("useGroupOpacity", False)
    buf = np.zeros((end-start, right-x, 4))
    for item in scene.items:
        _layer(buf, item, x, top-end, linear, 1 if group else opacity, blend, factor, additive)
    if group:
        buf *= opacity
    if isinstance(background, np.ndarray):
        bg = background[start:end].astype(float)/255.
        bg[..., :3] *= bg[..., 3:]
    elif isinstance(background, str) and background == "checker":
        pattern = ((np.arange(start, end)[:, None] // 8 + np.arange(right-x) // 8) % 2)
        bg = np.where(pattern[:, :, None], [191, 205, 224, 255], [255]*4) / 255.
    else:
        bg = np.array(background, dtype=float) / 255.
        bg[:3] *= bg[3]
    if additive:
        buf[..., :3] += bg[..., :3]
        buf[..., 3] = 1
    else:
        buf += bg*(1-buf[..., 3:])
        np.divide(buf[..., :3], buf[..., 3:], out=buf[..., :3], where=buf[..., 3:] > 0)
    out = np.floor(buf.clip(0, 1)*255 + .5).astype(np.uint8)
    out[out[..., 3] == 0] = 0
    return out


def _backdrop(out, background, start):
    """粒子のない画素は合成を省き、_paint と同じ 8 ビット値の背景だけを置く。"""
    height, width = out.shape[:2]
    if isinstance(background, np.ndarray):
        out[:] = background[start:start+height]
        out[out[..., 3] == 0] = 0
    elif isinstance(background, str) and background == "checker":
        pattern = (np.arange(start, start+height)[:, None] // 8 + np.arange(width) // 8) % 2
        out[:] = np.array([[255]*4, [191, 205, 224, 255]], np.uint8)[pattern]
    else:
        rgba = np.array(background, np.uint8)
        out.view(np.uint32)[:] = rgba.view(np.uint32) if rgba[3] else 0


def _merge(pieces, size):
    """粒子を奥から順に合成し、触れた画素の位置と値を返す。1 区切りなら画面分の配列を作らない。"""
    buffer = single = None
    for piece in pieces:
        if buffer is None and single is None:
            single = stack(lambda place: np.zeros((4, len(place))), *piece)
            continue
        if buffer is None:
            buffer, marked = np.zeros((4, size)), np.zeros(size, bool)
            place, current = single
            buffer[:, place], marked[place] = current, True
        place, current = stack(lambda p: buffer[:, p], *piece)
        buffer[:, place], marked[place] = current, True
    if buffer is None:
        if single:
            yield single
        return
    place = np.flatnonzero(marked)
    for i in range(0, len(place), CHUNK):
        yield place[i:i+CHUNK], buffer[:, place[i:i+CHUNK]]


def _particles(scene, box, background, bounds_only, **options):
    x, y, right, top = box
    width, height = right-x, top-y
    out = None if bounds_only else np.empty((height, width, 4), np.uint8)
    # 合成中の値が作業メモリの半分に収まる高さで区切る。
    band = max(1, min(STRIP, BUDGET // 2 // (width * 33)))
    clear = not isinstance(background, (np.ndarray, str)) and not background[3]
    found = []
    for start in range(0, height, band):
        end = min(start+band, height)
        with _WORK:
            if not bounds_only:
                _backdrop(out[start:end], background, start)
                flat = out[start:end].reshape(-1, 4)
                shown = flat.view(np.uint32)[:, 0]
            pieces = scene.paint((x, top-end, right, top-start), **options)
            for place, buf in _merge(pieces, (end-start)*width):
                color, alpha = buf[:3], buf[3]
                if not bounds_only and not clear:
                    bg = np.divide(flat[place].T, 255., order="C")
                    bg[:3] *= bg[3]
                    buf += bg*(1-alpha)
                np.divide(color, alpha, out=color, where=alpha > 0)
                np.clip(buf, 0, 1, out=buf)
                buf *= 255
                buf += .5
                values = buf.T.astype(np.uint8, order="C")
                if bounds_only:
                    rows, cols = np.divmod(place[values[:, 3] > 0], width)
                    if len(rows):
                        found.append((x+int(cols.min()), top-start-int(rows.max())-1,
                                      x+int(cols.max())+1, top-start-int(rows.min())))
                else:
                    values = values.view(np.uint32)[:, 0]
                    values[alpha < 1] = 0
                    shown[place] = values
    return union(found) if bounds_only else out


def draw(scene, box=None, *, linear=False, opacity=1., blend=(255, 255, 255),
         factor=0., additive=False, background=None, band=128, bounds_only=False):
    box = box or scene.screen
    x, y, right, top = box
    w, h = right-x, top-y
    if min(w, h) < 1 or max(w, h) > scene.doc.limit:
        raise Problem("LIMIT_EXCEEDED", "描画範囲が上限外です")
    if not (0 <= opacity <= 1 and 0 <= factor <= 1):
        raise Problem("INVALID_ARGUMENT", "係数は 0～1 です", 2)
    modes = None
    if isinstance(scene, ParticleScene):
        # None はエミッターごとの設定、真偽値は全粒子への一時指定。
        modes = scene.additive if additive is None else np.full(len(scene.additive), additive)
        additive = scene.glowing if additive is None else additive
    if background is None:
        background = (0, 0, 0, 255 if additive else 0)
    if isinstance(background, np.ndarray):
        if background.shape != (h, w, 4):
            raise Problem("INVALID_SIZE", "背景 PNG は出力と同じ寸法にしてください", 2)
    elif additive and background != "checker" and background[3] != 255:
        raise Problem("INVALID_ARGUMENT", "加算合成には不透明な背景が必要です", 2)
    blend = np.array(blend[:3]) / 255.
    band = max(1, min(band, BUDGET // (w * 768)))
    found = []
    try:
        if modes is not None:
            return _particles(scene, box, background, bounds_only, linear=linear, opacity=opacity,
                              blend=blend, factor=factor, additive=modes)
        out = None if bounds_only else np.empty((h, w, 4), np.uint8)
        for start in range(0, h, band):
            end = min(start+band, h)
            with _WORK:
                pixels = _paint(scene, box, start, end, linear, opacity, blend,
                                factor, additive, background)
                if bounds_only:
                    rows, cols = np.nonzero(pixels[..., 3])
                    if len(rows):
                        found.append((x+int(cols.min()), top-start-int(rows.max())-1,
                                      x+int(cols.max())+1, top-start-int(rows.min())))
                else:
                    out[start:end] = pixels
        return union(found) if bounds_only else out
    except MemoryError as exc:
        raise Problem("LIMIT_EXCEEDED", "描画用メモリを確保できません") from exc


def visible(scene, **settings):
    if scene.geometry is None:
        return None
    return draw(scene, scene.geometry, bounds_only=True,
                linear=settings.get("linear", False), opacity=settings.get("opacity", 1.))
