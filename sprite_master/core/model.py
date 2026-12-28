"""単一画像の状態と、入口間で共有する診断。"""

from dataclasses import dataclass, field
from functools import cached_property
from collections import defaultdict

import numpy as np


# 制作対象とプロジェクトの、名前と説明の上限
NAME_LENGTH, MEMO_LENGTH = 100, 1000


def described(definition, name=None, memo=None):
    """名前と説明を替えた定義。None は変えず、空の説明は項目ごと除く。並びは Schema に合わせる。"""
    values = {"name": definition.get("name") if name is None else name,
              "memo": definition.get("memo") if memo is None else memo}
    head = ("type", "formatVersion")
    return ({k: definition[k] for k in head} | {k: v for k, v in values.items() if v} |
            {k: v for k, v in definition.items() if k not in (*head, "name", "memo")})


class Problem(Exception):
    def __init__(self, code, message, status=3):
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class Snapshot:
    target: str
    definition: dict
    images: dict
    editor: dict
    project: dict
    revision: str
    animations: dict = field(default_factory=dict)
    readonly: str | None = None
    palettes: dict = field(default_factory=dict)
    identities: dict = field(default_factory=dict)
    inputs: dict = field(default_factory=dict)
    tints: dict = field(default_factory=dict)
    groups: list = field(default_factory=list)      # アニメーションステート群

    def __post_init__(self):
        if self.identities.keys() != self.images.keys():
            object.__setattr__(self, "identities", {
                k: self.identities.get(k, object()) for k in self.images
            })

    @property
    def binding(self):
        return dict(name=None, mode="None", dithering="None") | self.editor.get("palette", {})

    @property
    def particle(self):
        return self.definition.get("type") == "Particle"

    @property
    def elements(self):
        return self.definition["elements"]

    @property
    def preview(self):
        return self.project.get("preview", {})

    @property
    def limit(self):
        return self.project.get("limits", {}).get("maxPreviewDimension", 16384)

    @property
    def locks(self):
        return self.editor.get("locks", {})

    @cached_property
    def nodes(self):
        return {e["id"]: e for e in self.elements}

    @cached_property
    def children(self):
        groups = defaultdict(list)
        for e in self.elements:
            groups[e.get("parentId")].append(e["id"])
        return groups

    def branch(self, key):
        pending = [key]
        while pending:
            node = pending.pop()
            yield node
            pending.extend(reversed(self.children.get(node, ())))

    def check(self):
        maximum = self.project.get("limits", {}).get("maxElements", 4096)
        if len(self.elements) > maximum:
            raise Problem("LIMIT_EXCEEDED", "要素数の上限を超えています")
        if len({k.casefold() for k in self.nodes}) != len(self.elements):
            raise Problem("DUPLICATE_ID", "要素 ID の重複です")
        if len({k.casefold() for k in self.images}) != len(self.images):
            raise Problem("DUPLICATE_ID", "画像名の重複です")
        for item in self.elements:
            parent = item.get("parentId")
            if parent is not None and parent not in self.nodes:
                raise Problem("PARENT_NOT_FOUND", parent)
            if item["image"] is not None and item["image"] not in self.images:
                raise Problem("IMAGE_NOT_FOUND", item["image"])
        if sum(1 for _ in self.branch(None)) != len(self.elements) + 1:
            raise Problem("CIRCULAR_REFERENCE", "親子関係に循環があります")
        return self

    def tree(self, element=None):
        locked = set(self.locks.get("elements", ()))
        items = {key: dict(elementId=key, image=e["image"], locked=key in locked, children=[])
                 for key, e in self.nodes.items()}
        roots = []
        for key, e in self.nodes.items():
            parent = e.get("parentId")
            (roots if parent is None else items[parent]["children"]).append(items[key])
        if element and element not in items:
            raise Problem("ELEMENT_NOT_FOUND", element)
        return [items[element]] if element else roots


def color_at(pixels, x, y):
    from .colors import hex_color

    height, width = pixels.shape[:2]
    if not (0 <= x < width and 0 <= y < height):
        raise Problem("OUT_OF_BOUNDS", "画像の外です")
    return hex_color(pixels[y, x])
