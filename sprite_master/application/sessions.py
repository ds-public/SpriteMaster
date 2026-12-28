"""タブ単位の状態。変更していない PNG バッファは世代をまたいで共有する。"""

from dataclasses import replace

import numpy as np

from ..core.checks import inspect
from ..core.colors import VERSION, canonical
from ..core.field_locks import TITLES, locked
from ..core.motion import as_key, base, duration, evaluate, events, track
from ..core.particles import solo
from ..core.model import Problem, color_at
from ..core.structure import edit, normalized
from .history import Budget, Delta
from .playback import Playback


def different(a, b):
    return (a is not b and (a.animations != b.animations or a.editor != b.editor or a.groups != b.groups or a.images.keys() != b.images.keys()
            or normalized(a) != normalized(b)
            or any(p is not b.images[k] and not np.array_equal(p, b.images[k])
                   for k, p in a.images.items())))


class Session:
    def __init__(self, snapshot, budget=None, importer=None):
        self.base = self.doc = snapshot
        self.selected = next(iter(snapshot.nodes), None)
        self.animation = None
        self.pending_extension = False
        self._pose_source = None
        self.frame = 0.
        self.auto_key = True
        self.loop = False
        self.playing = False
        self.budget = budget or Budget()
        self.budget.tabs.add(self)
        self.importer = importer
        self.pinned = False
        self.override = None
        self.warnings = []
        self.undo_stack = []
        self.redo_stack = []
        self.pending = None
        self.generation = 0
        self._solo = None
        self.play = Playback(self) if snapshot.particle else None
        if self.play and snapshot.definition["behaviors"]:
            self.play.select(snapshot.definition["behaviors"][0]["id"])

    @property
    def mode(self):
        """プレビューの対象。複合スプライトは常に Sprite。"""
        if not self.play:
            return "Sprite"
        return "Animation" if self.animation else "Behavior" if self.play.behavior else "Part"

    @property
    def moving(self):
        return self.playing or bool(self.play and self.play.running)

    def stop(self):
        self.playing = False
        if self.play:
            self.play.running = False

    def show_part(self, key):
        """パーツの静止表示へ切り替える。"""
        self.stop()
        self.animation = None
        self.play.select(None)
        self.selected = key

    def show_behavior(self, name, emitter=None):
        self.playing = False
        self.animation = None
        self.play.select(name, emitter)
        item = self.play.emitter_of()
        if item:
            self.selected = item["elementId"]

    def show_animation(self, name):
        """パーティクルではアニメーションの対象パーツも選択する。"""
        self.stop()
        self.animation = name
        self.frame = 0.
        self._follow()

    def _follow(self):
        tracks = self.doc.animations[self.animation]["tracks"] if self.play and self.animation else []
        if tracks and tracks[0]["elementId"] in self.doc.nodes:
            self.selected = tracks[0]["elementId"]

    def shown(self, pending=True):
        """画面に置く姿勢。パーツは 1 件だけを中央に配置する。"""
        doc = self.pose(pending)
        if not self.play:
            return doc
        if self._solo is None or self._solo[0] is not doc or self._solo[1] != self.selected:
            result = (solo(doc, self.selected) if self.selected in doc.nodes else
                      replace(doc, definition=dict(type="CompositeSprite", formatVersion=VERSION, elements=[])))
            self._solo = doc, self.selected, result
        return self._solo[2]

    def pose(self, pending=True):
        doc = self.pending if pending and self.pending else self.doc
        if self.animation in doc.animations:
            args = self.animation, self.frame, self.loop and self.playing
            if self._pose_source is not doc or self._pose_args != args:
                self._pose = evaluate(doc, *args)
                self._pose_source, self._pose_args = doc, args
            return self._pose
        return doc

    def begin_edit(self):
        self.playing = False
        self.frame = int(self.frame+.5)

    def advance(self, delta):
        anim = self.doc.animations[self.animation]
        end = duration(anim)
        target = self.frame+delta
        passed = events(anim, self.frame, target, self.loop)
        if self.loop and end:
            self.frame = target % end
        else:
            self.frame = min(end, target)
            if self.frame == end:
                self.playing = False
        return passed

    def stage_pose(self, key, values):
        if not self.animation:
            for name in values:
                if name in locked(self.doc, key):
                    raise Problem("ELEMENT_LOCKED", f"{key} の{TITLES[name]}はロック中です。「画像・トランスフォーム」の鍵で外せます", 5)
            self.pending, _ = edit(self.doc, dict(type="SetElement", elementId=key, values=values), None, [])
            return
        self.begin_edit()
        doc = self.doc
        self.pending = None
        self.pending_extension = False
        for prop, value in values.items():
            row = track(doc.animations[self.animation], key) or {}
            keys = row.get(prop, [])
            if not self.auto_key and not any(k["frame"] == self.frame for k in keys):
                continue
            if value == base(self.pose(False).nodes[key], prop):
                continue
            k = as_key(prop, self.frame, value)
            prior = [item for item in keys if item["frame"] <= self.frame]
            if prior and "ease" in prior[-1]:
                k["ease"] = prior[-1]["ease"]
            if prop == "rotation" and prior:
                k["direction"] = prior[-1].get("direction", 0)
            op = dict(type="SetKey", animation=self.animation, property=prop, elementId=key, key=k)
            doc, needs = edit(doc, op, None, [])
            if needs:
                self.pending_extension = True
        self.pending = doc

    def stage_operations(self, operations):
        """ドラッグ中の仮の変更。確定は commit、取り消しは cancel で行う。"""
        self.check_editable()
        doc = self.doc
        for op in operations:
            doc, _ = edit(doc, op, None, [], {})
        inspect(doc, unused=False)
        self.pending = doc

    @property
    def image(self):
        if self.override in self.doc.images:
            return self.override
        if self.playing and hasattr(self, "play_image"):
            return self.play_image
        return self.pose(False).nodes.get(self.selected, {}).get("image")

    @property
    def pixels(self):
        return self.doc.images.get(self.image)

    @property
    def dirty(self):
        return different(self.base, self.doc)

    def check_editable(self):
        if self.doc.readonly:
            raise Problem(self.doc.readonly, "読み取り専用です", 5)

    def change(self, operations, screen, confirm=False):
        self.check_editable()
        doc = self.doc
        self.warnings = []
        context = {"warnings": self.warnings}
        for op in operations:
            if op["type"] == "ImportImage":
                path = op["source"]
                image, fingerprint = self.importer(path)
                context["imports"] = {path: image}
                doc = replace(doc, inputs=doc.inputs | {path: fingerprint})
            doc, needs = edit(doc, op, screen, [], context)
            if needs and not confirm:
                raise Problem("CONFIRMATION_REQUIRED", f"{op['type']} の削除・上書き・尺延長またはロック解除を続けますか？", 7)
        self.pending = doc
        self.commit(confirm)

    def stage(self, x, y, color):
        self.check_editable()
        color = canonical(color)
        if self.pixels is None:
            raise Problem("IMAGE_NOT_FOUND", "画像を選択してください")
        color_at(self.pixels, x, y)
        self.pending, _ = edit(self.doc, dict(type="SetPixel", image=self.image, x=x, y=y,
                                            color=color), None, [])

    def view(self):
        return (self.pending or self.doc).images.get(self.image)

    def cancel(self):
        self.pending = None
        self.pending_extension = False

    def entries(self):
        return self.undo_stack + self.redo_stack

    def commit(self, confirm=False):
        if self.pending_extension:
            raise Problem("CONFIRMATION_REQUIRED", "明示尺の延長には確認が必要です", 7)
        doc = self.pending
        if doc and different(self.doc, doc):
            if doc.particle and (doc.definition is not self.doc.definition or doc.animations != self.doc.animations):
                # 操作の途中だけの不整合は許し、履歴に入れる前に全体を検査する。
                try:
                    inspect(doc, unused=False)
                except Problem:
                    self.cancel()
                    raise
            delta = Delta(self.doc, doc, self.selected)
            self.budget.push(self, delta, confirm)
            self.doc = doc
            self.refresh()
        self.cancel()

    def refresh(self):
        if self.animation not in self.doc.animations:
            self.animation = None
            self.playing = False
        if self.selected not in self.doc.nodes:
            self.selected = next(iter(self.doc.nodes), None)
        if self.override not in self.doc.images:
            self.override = None
            self.pinned = False
        if self.play:
            self.play.refresh()
            self._follow()
        self.generation += 1

    def history(self, redo=False):
        self.cancel()
        source, dest = self.undo_stack, self.redo_stack
        if redo:
            source, dest = dest, source
        if source:
            delta = source[-1]
            self.doc = delta.restore(self.doc, redo)
            self.selected, delta.selected = delta.selected, self.selected
            dest.append(source.pop())
            self.refresh()
