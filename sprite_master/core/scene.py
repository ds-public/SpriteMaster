"""階層を反復走査し、基本姿勢の配置・表示・選択用の変換を共有する。"""

from dataclasses import dataclass
import math

import numpy as np

from .colors import rgba
from .model import Problem


def xy(value):
    return np.array([value["x"], value["y"]], dtype=float)


def pair(point):
    return dict(x=float(point[0]), y=float(point[1]))


def snap(value):
    return np.copysign(np.floor(np.abs(value) + 0.5), value)


def rotation(degrees):
    angle = degrees % 360
    if angle % 90 == 0:
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(angle // 90)]
    else:
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return np.array([[c, -s], [s, c]], dtype=float)


@dataclass
class Pose:
    matrix: np.ndarray
    size: np.ndarray
    pivot: np.ndarray
    scale: float
    visible: bool

    def anchor(self, e):
        return (xy(e["anchor"]) - self.pivot) * self.size


@dataclass
class Draw:
    key: str
    image: np.ndarray
    rgba: np.ndarray
    inverse: np.ndarray
    box: tuple
    corners: np.ndarray

    def sample_at(self, x, y):
        a, b = self.inverse
        return a[0]*x + a[1]*y + a[2], b[0]*x + b[1]*y + b[2]


def union(boxes):
    if not boxes:
        return None
    x, y, right, top = zip(*boxes)
    return min(x), min(y), max(right), max(top)


def sample(image, u, v, linear):
    if not linear:
        rgba = image[v.astype(int), u.astype(int)] / 255.
        rgba[:, :3] *= rgba[:, 3:]
        return rgba
    h, w = image.shape[:2]
    x = np.floor(u - .5).astype(int)
    y = np.floor(v - .5).astype(int)
    fx, fy = u - .5 - x, v - .5 - y
    result = np.zeros((len(u), 4))
    for i, wx in enumerate((1 - fx, fx)):
        for j, wy in enumerate((1 - fy, fy)):
            texel = image[(y+j).clip(0, h-1), (x+i).clip(0, w-1)] / 255.
            texel[:, :3] *= texel[:, 3:]
            result += texel * (wx*wy)[:, None]
    return result


def screen_of(doc, width, height, scale):
    if not all(math.isfinite(v) and v > 0 for v in (width, height, scale)):
        raise Problem("INVALID_SIZE", "画面寸法と倍率は正の有限値で指定してください")
    if max(width, height) * scale > doc.limit:
        raise Problem("LIMIT_EXCEEDED", "画面寸法が上限外です")
    return 0, 0, math.ceil(width*scale), math.ceil(height*scale)


class Scene:
    def __init__(self, doc, width, height, scale=1, pixel_snap=True):
        self.doc = doc
        self.scale = scale
        self.screen = screen_of(doc, width, height, scale)
        self.poses = {None: Pose(np.eye(3), np.array([width, height]), np.zeros(2), 1., True)}
        draws = {}
        with np.errstate(all="raise", under="ignore"):
            for key in doc.branch(None):
                if key is None:
                    continue
                try:
                    draw = self._place(doc.nodes[key], pixel_snap)
                except (ArithmeticError, ValueError, np.linalg.LinAlgError) as exc:
                    raise Problem("TRANSFORM_ERROR", f"{key} 基本姿勢の数値限界です") from exc
                if draw:
                    draws[key] = draw
        self.items = [draws[k] for k in self._order() if k in draws]
        self.geometry = union([item.box for item in self.items])

    def _place(self, e, pixel_snap):
        key = e["id"]
        parent = self.poses[e["parentId"]]
        size = np.array([e["size"]["width"], e["size"]["height"]], dtype=float)
        pivot = xy(e["pivot"])
        scale = parent.scale * float(e["scale"])
        if not math.isfinite(scale) or (not scale and parent.scale and e["scale"]):
            raise ArithmeticError
        offset = parent.anchor(e) + xy(e["position"])
        local = np.eye(3)
        local[:2, 2] = offset
        local[:2, :2] = rotation(e["rotation"]) * float(e["scale"]) * np.array(
            [-1 if e["flipX"] else 1, -1 if e["flipY"] else 1])
        world = parent.matrix @ local
        if not np.isfinite(world).all() or (scale and not world[:2, :2].any()):
            raise ArithmeticError
        visible = parent.visible and e["visible"]
        self.poses[key] = Pose(world, size, pivot, scale, visible)
        if not visible or not scale or not size.all() or not e["image"]:
            return None
        image = self.doc.images[e["image"]]
        h, w = image.shape[:2]
        # 原画像の左上を基準とするピクセル座標から画面への写像。
        transform = world.copy()
        transform[:2] *= self.scale
        if pixel_snap:
            transform[:2, 2] = snap(transform[:2, 2])
        transform[:2, 2] += transform[:2, :2] @ ((np.array([0., 1.]) - pivot) * size)
        transform[:2, :2] *= size / [w, -h]
        corners = np.array([[0, 0, 1], [w, 0, 1], [w, h, 1], [0, h, 1]]) @ transform[:2].T
        inverse = np.linalg.inv(transform)[:2]
        if not np.isfinite(inverse).all() or not np.isfinite(corners).all():
            raise ArithmeticError
        box = (*map(math.floor, corners.min(axis=0)), *map(math.ceil, corners.max(axis=0)))
        if key in self.doc.tints:
            color = np.asarray(self.doc.tints[key])
        else:
            color = rgba(e["color"]) / 255.
        return Draw(key, image, color, inverse, box, corners)

    def _order(self):
        stack = [(None, False)]
        while stack:
            key, emit = stack.pop()
            if emit:
                yield key
                continue
            siblings = sorted(self.doc.children.get(key, ()),
                              key=lambda k: self.doc.nodes[k]["priority"])
            before = [(k, False) for k in siblings if self.doc.nodes[k]["priority"] < 0]
            after = [(k, False) for k in siblings[len(before):]]
            stack.extend(reversed(before + [(key, True)] + after))

    def hit(self, x, y, transparent=False):
        result = []
        locked = set(self.doc.locks.get("elements", ()))
        for item in reversed(self.items):
            if item.key in locked:
                continue
            u, v = item.sample_at(x*self.scale, y*self.scale)
            h, w = item.image.shape[:2]
            if 0 <= u < w and 0 <= v < h and (transparent or item.image[int(v), int(u), 3]):
                result.append(item.key)
        return result
