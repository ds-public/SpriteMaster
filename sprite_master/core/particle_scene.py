"""粒子をまとめて配置・合成する。画素の規則と計算順は Scene と rendering に合わせる。"""

import numpy as np

from .model import Problem
from .scene import screen_of, snap, union

# 一度に展開する画素数。中間配列を作業メモリの上限内に保つ。
CHUNK = 1 << 18


def rotations(degrees):
    angle = degrees % 360
    c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    for quarter, (x, y) in enumerate(((1, 0), (0, 1), (-1, 0), (0, -1))):
        exact = angle == quarter*90
        c[exact], s[exact] = x, y
    return np.stack([np.stack([c, -s], axis=1), np.stack([s, c], axis=1)], axis=1)


class ParticleScene:
    """指定時刻の全粒子。origin は論理画面上の発生原点で、省略時は中央。"""

    def __init__(self, player, time, width, height, scale=1, pixel_snap=True, origin=None, emitters=None,
                 trail=None):
        self.doc = player.doc
        self.scale = scale
        self.screen = screen_of(self.doc, width, height, scale)
        origin = np.array([width/2, height/2] if origin is None else origin, float)
        self.clouds = player.clouds(time, emitters)
        # 発生原点の移動履歴は (時刻, x, y) の昇順で、World の粒子だけに使う。
        self.trail, self.time = trail, time
        # 粒子がない瞬間でも背景の扱いが変わらないよう、設定から判定する。
        self.glowing = any(c.emitter["blendMode"] == "Additive" for c in self.clouds)
        try:
            with np.errstate(all="raise", under="ignore"):
                self._place([(i, c) for i, c in enumerate(self.clouds) if len(c.age)], origin, pixel_snap)
        except (ArithmeticError, ValueError, np.linalg.LinAlgError) as exc:
            raise Problem("TRANSFORM_ERROR", f"{player.behavior['id']} {time} 秒で数値限界を超えました") from exc
        self.geometry = union([tuple(map(int, (*self.boxes[:, :2].min(axis=0), *self.boxes[:, 2:].max(axis=0))))]
                              if len(self.boxes) else [])

    def _place(self, clouds, origin, pixel_snap):
        self.images, numbers = [], {}
        rows = []
        for number, cloud in clouds:
            part = cloud.part
            lookup = []
            for name in part.names:
                if name not in numbers:
                    numbers[name] = len(numbers)
                    self.images.append(self.doc.images[name])
                lookup.append(numbers[name])
            image = np.array(lookup)[part.image]
            pivot = np.array([self.doc.nodes[cloud.emitter["elementId"]]["pivot"][k] for k in "xy"], float)
            turn = rotations(cloud.rotation)*cloud.scale[:, None, None]
            matrix = turn @ (rotations(part.rotation)*part.scale[:, None, None]
                             * np.where(part.flip, -1, 1)[:, None, :])
            start = origin
            if self.trail:
                times, x, y = np.array(self.trail).T
                births = self.time-cloud.age
                start = np.stack([np.interp(births, times, x), np.interp(births, times, y)], axis=1)
            point = start+cloud.position+(turn @ part.position[:, :, None])[:, :, 0]
            drawn = part.visible & (cloud.scale*part.scale > 0) & part.size.all(axis=1)
            additive = np.full(len(image), cloud.emitter["blendMode"] == "Additive")
            owner = np.full(len(image), number)
            rows.append([a[drawn] for a in (image, matrix, point, part.size, np.tile(pivot, (len(image), 1)),
                                            cloud.color*part.color, additive, owner)])
        if not rows:
            rows = [[np.empty(0, int), np.empty((0, 2, 2)), *np.empty((3, 0, 2)), np.empty((0, 4)), np.empty(0, bool),
                     np.empty(0, int)]]
        self.image, matrix, point, size, pivot, self.rgba, self.additive, self.owner = map(np.concatenate, zip(*rows))
        shapes = np.array([i.shape[1::-1] for i in self.images] or [(8, 8)], float)
        self.extent = shapes[self.image]
        self.rgba = np.ascontiguousarray(self.rgba.T)
        matrix = matrix*self.scale
        point = point*self.scale
        if pixel_snap:
            point = snap(point)
        point = point+(matrix @ ((np.array([0., 1.])-pivot)*size)[:, :, None])[:, :, 0]
        matrix = matrix*(size/(self.extent*[1, -1]))[:, None, :]
        world = np.tile(np.eye(3), (len(point), 1, 1))
        world[:, :2, :2], world[:, :2, 2] = matrix, point
        self.inverse = np.linalg.inv(world)[:, :2]
        unit = np.array([[0, 0], [1, 0], [1, 1], [0, 1]])
        corners = (unit*self.extent[:, None, :]) @ matrix.transpose(0, 2, 1)+point[:, None, :]
        if not (np.isfinite(self.inverse).all() and np.isfinite(corners).all()):
            raise ArithmeticError
        low, high = np.floor(corners.min(axis=1)), np.ceil(corners.max(axis=1))
        if len(low) and max(-low.min(), high.max()) > 2**53:
            raise ArithmeticError
        self.boxes = np.concatenate([low, high], axis=1).astype(np.int64)

    def hit(self, x, y, transparent=True):
        """画面上の点にある粒子の発生元を、手前から重複なしで返す。"""
        point = np.array([x, y, 1.])*[self.scale, self.scale, 1]
        u, v = (self.inverse @ point).T if len(self.inverse) else np.empty((2, 0))
        found = np.flatnonzero((u >= 0) & (v >= 0) & (u < self.extent[:, 0]) & (v < self.extent[:, 1]))
        if not transparent:
            found = [i for i in found if self.images[self.image[i]][int(v[i]), int(u[i]), 3] and self.rgba[3, i] > 0]
        return list(dict.fromkeys(self.clouds[self.owner[i]].emitter["id"] for i in found[::-1]))

    def paint(self, box, linear, opacity, blend, factor, additive):
        """box 内の画素を奥から順に、(位置, 乗算済み RGBA の成分別配列, 背後を残す割合) で返す。"""
        x, y, right, top = box
        width = right-x
        left, low = np.maximum(self.boxes[:, 0], x), np.maximum(self.boxes[:, 1], y)
        wide = np.minimum(self.boxes[:, 2], right)-left
        high = np.minimum(self.boxes[:, 3], top)-low
        inside = np.flatnonzero((wide > 0) & (high > 0))
        for item, row in self._rows(inside, top-low-high, high, wide):
            found = self._fragments(item, row, left, wide, x, top, width, linear)
            if found is None:
                continue
            who, where, src = found
            color, alpha = src[:3], src[3]
            if factor:
                for c, channel in enumerate(color):
                    channel[:] = channel*self.rgba[c].take(who)*(1-factor)+blend[c]*factor*alpha
            else:
                for c, channel in enumerate(color):
                    channel *= self.rgba[c].take(who)
            src *= self.rgba[3].take(who)*opacity
            keep = 1-alpha
            if additive.any():
                glow = additive[who]
                alpha[glow] = 0
                keep[glow] = 1
            yield where, src, keep

    @staticmethod
    def _rows(inside, first, high, wide):
        """粒子の前後関係を保ち、画素数が CHUNK 以下になるよう行単位で区切る。"""
        ends = np.cumsum(high[inside])
        begin = 0
        while begin < len(inside):
            stop = max(begin+1, int(np.searchsorted(ends, (ends[begin-1] if begin else 0)+CHUNK, side="right")))
            group = inside[begin:stop]
            begin = stop
            counts = high[group]
            item = np.repeat(group, counts)
            row = np.arange(len(item))-np.repeat(np.cumsum(counts)-counts, counts)+first[item]
            pixels = np.cumsum(wide[item])
            i = 0
            while i < len(item):
                j = max(i+1, int(np.searchsorted(pixels, (pixels[i-1] if i else 0)+CHUNK, side="right")))
                yield item[i:j], row[i:j]
                i = j

    def _fragments(self, item, row, left, wide, x, top, width, linear):
        a, b = self.inverse[item, 0], self.inverse[item, 1]
        py = top-row-.5
        extent = self.extent[item]
        # 行ごとに画像と重なる横範囲を求めて候補を減らす。誤差分は 1 画素ずつ広げ、後で厳密に判定する。
        begin, end = left[item].astype(float), (left+wide)[item].astype(float)
        for c, size in ((a, extent[:, 0]), (b, extent[:, 1])):
            rest = c[:, 1]*py+c[:, 2]
            slope = np.where(np.abs(c[:, 0]) < 1e-9, 1, c[:, 0])
            p, q = -rest/slope, (size-rest)/slope
            free = np.abs(c[:, 0]) < 1e-9
            begin = np.where(free, begin, np.maximum(begin, np.floor(np.minimum(p, q))-1))
            end = np.where(free, end, np.minimum(end, np.ceil(np.maximum(p, q))+1))
        counts = np.maximum(end-begin, 0).astype(np.int64)
        total = int(counts.sum())
        if not total:
            return None

        def spread(values):
            return np.repeat(values, counts)

        column = np.arange(total)+spread(begin.astype(np.int64)-(np.cumsum(counts)-counts))
        px = column+.5
        u = spread(a[:, 0])*px+spread(a[:, 1]*py)+spread(a[:, 2])
        v = spread(b[:, 0])*px+spread(b[:, 1]*py)+spread(b[:, 2])
        w, h = ((extent[0, i] if (extent[:, i] == extent[0, i]).all() else spread(extent[:, i])) for i in (0, 1))
        hit = np.flatnonzero((u >= 0) & (u < w) & (v >= 0) & (v < h))
        if not len(hit):
            return None
        who = spread(item)[hit]
        where = (spread(row*width-x)+column)[hit]
        u, v = u[hit], v[hit]
        if len(self.images) == 1:
            return who, where, texture(self.images[0], u, v, linear)
        src = np.empty((4, len(hit)))
        kinds = self.image[who]
        for i in np.unique(kinds):
            at = np.flatnonzero(kinds == i)
            src[:, at] = texture(self.images[i], u[at], v[at], linear)
        return who, where, src


def texture(image, u, v, linear):
    """scene.sample と同じ値を、成分別の連続した配列で返す。"""
    h, w = image.shape[:2]
    pixels = np.ascontiguousarray(image).reshape(-1).view(np.uint32)

    def fetch(x, y):
        texel = pixels.take(y*w+x).view(np.uint8).reshape(-1, 4)
        result = np.divide(texel.T, 255., order="C")
        result[:3] *= result[3]
        return result

    if not linear:
        return fetch(u.astype(int), v.astype(int))
    x, y = np.floor(u-.5).astype(int), np.floor(v-.5).astype(int)
    fx, fy = u-.5-x, v-.5-y
    result = np.zeros((4, len(u)))
    columns = [(x+i).clip(0, w-1) for i in (0, 1)]
    for i, wx in enumerate((1-fx, fx)):
        for j, wy in enumerate((1-fy, fy)):
            result += fetch(columns[i], (y+j).clip(0, h-1))*(wx*wy)
    return result


def stack(target, where, src, keep):
    """同じ画素の重なりを奥から順に合成する。target は位置ごとの現在値。"""
    count = len(where)
    shift = max(1, count-1).bit_length()
    # 位置と前後順を 1 整数にまとめ、並べ替え後も奥から順になるようにする。
    key = np.sort((where.astype(np.int64) << shift) | np.arange(count))
    order = key & ((1 << shift)-1)
    place = key >> shift
    first = np.flatnonzero(np.diff(place, prepend=-1))
    depth = np.diff(first, append=count)
    by = np.argsort(-depth, kind="stable")
    first, falling, place = first[by], -depth[by], place[first[by]]
    current = target(place)
    for level in range(int(-falling[0])):
        n = int(np.searchsorted(falling, -level, side="left"))
        at = order.take(first[:n]+level)
        rest = keep.take(at)
        for channel, values in zip(current, src):
            channel[:n] = values.take(at)+channel[:n]*rest
    return place, current
