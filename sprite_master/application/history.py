"""表示用の現画像を履歴に保持せず、変更矩形だけを戻す。"""

from dataclasses import replace
from itertools import count
import json
from weakref import WeakSet

import numpy as np

from ..core.model import Problem


class Delta:
    sequence = count()

    def __init__(self, before, after, selected):
        self.order = next(self.sequence)
        self.selected = selected
        self.states = []
        self.orders = []
        self.changed = {n for n in before.animations.keys() | after.animations.keys()
                        if before.animations.get(n) != after.animations.get(n)}
        self.structure = {}
        for current, other in ((before, after), (after, before)):
            changed = [e for e in current.elements if e != other.nodes.get(e["id"])]
            order = tuple(current.nodes) if tuple(current.nodes) != tuple(other.nodes) else None
            self.orders.append(order)
            definition = dict(current.definition, elements=changed)
            motions = {n: current.animations[n] for n in self.changed if n in current.animations}
            for anim in motions.values():
                self.measure(anim)
            self.states.append(replace(current, definition=definition, images={}, palettes={}, animations=motions))
            if current.definition != other.definition:
                self.measure(definition)
                if order:
                    self.measure(order)
            if current.editor != other.editor:
                self.measure(current.editor)
            if current.groups != other.groups:
                self.measure(current.groups)
        self.ids = [d.identities for d in (before, after)]
        self.parts = {}
        for name in before.images.keys() | after.images.keys():
            a, b = before.images.get(name), after.images.get(name)
            if a is b:
                continue
            if a is None or b is None or a.shape != b.shape:
                self.parts[name] = (None, a, b)
                continue
            mask = (a.view("u4") != b.view("u4")).reshape(a.shape[:2])
            rows, cols = np.flatnonzero(mask.any(1)), np.flatnonzero(mask.any(0))
            if len(rows):
                region = np.s_[rows[0]:rows[-1]+1, cols[0]:cols[-1]+1]
                self.parts[name] = (region, a[region].copy(), b[region].copy())

    def measure(self, value):
        self.structure[id(value)] = len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())

    def buffers(self):
        yield from self.structure.items()
        for _, *arrays in self.parts.values():
            for array in arrays:
                if array is not None:
                    yield id(array), array.nbytes

    def restore(self, current, redo):
        images = current.images.copy()
        for name, (region, before, after) in self.parts.items():
            value = after if redo else before
            if value is None:
                del images[name]
            elif region is None:
                images[name] = value
            else:
                pixels = images[name].copy()
                pixels[region] = value
                pixels.flags.writeable = False
                images[name] = pixels
        state = self.states[redo]
        nodes = current.nodes | state.nodes
        order = self.orders[redo]
        elements = [nodes[k] for k in (current.nodes if order is None else order)]
        definition = dict(state.definition, elements=elements)
        motions = {n: a for n, a in current.animations.items() if n not in self.changed}
        return replace(state, animations=motions | state.animations,
                       definition=definition, images=images, identities=self.ids[redo],
                       palettes=current.palettes, revision=current.revision,
                       project=current.project).check()


class Budget:
    def __init__(self, limit=100, capacity=512 << 20):
        self.tabs = WeakSet()
        self.limit, self.capacity = limit, capacity

    @property
    def used(self):
        return sum(dict(pair for tab in self.tabs for item in tab.entries()
                        for pair in item.buffers()).values())

    def trim(self):
        while True:
            tabs = [s for s in self.tabs if len(s.entries()) > self.limit]
            if not tabs and self.used <= self.capacity:
                return
            candidates = [stack for s in tabs or self.tabs
                          for stack in (s.undo_stack, s.redo_stack) if stack]
            min(candidates, key=lambda stack: stack[0].order).pop(0)

    def push(self, tab, item, confirmed):
        oversized = sum(dict(item.buffers()).values()) > self.capacity
        if oversized and not confirmed:
            raise Problem("CONFIRMATION_REQUIRED", "容量超過のためこのタブの履歴を消去しますか？", 7)
        tab.redo_stack.clear()
        if oversized:
            tab.undo_stack.clear()
        else:
            tab.undo_stack.append(item)
            self.trim()
