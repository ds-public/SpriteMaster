"""挙動とエミッターの一覧、および設定欄。"""

import re

import numpy as np
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMenu, QPushButton, QSizePolicy, QTableWidget, QTableWidgetItem, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..core.behaviors import merge
from ..core.colors import NOTATION, canonical, hex_color, opaque, rgba, valid
from ..core.model import Problem
from ..core.palettes import titles
from ..core.particles import estimate, over_life
from . import theme
from . import dialogs
from .inspector import CompactNumber
from .panels import ColorButton, section
from .naming import NameDialog, same_id
from .timeline import EASES
from .tips import MOTION, current, identity, rows
from .tools import ask, input_text

ROLE = Qt.ItemDataRole.UserRole
BIG = 1e9
CHOICES = dict(
    blendMode=[("通常合成", "Alpha"), ("加算", "Additive")],
    orientation=[("画像の角度のまま", "Free"), ("進行方向に向ける", "Velocity")],
    directionMode=[("指定方向", "Fixed"), ("外向き", "Outward")],
    shape=[("点", "Point"), ("円", "Circle"), ("矩形", "Rectangle")],
    simulationSpace=[("発生原点に追従", "Local"), ("画面に残す", "World")],
    random=[("毎回変更", "Time"), ("固定", "Fixed")],
    animation=[("1 回再生", "Once"), ("ループ", "Loop"), ("寿命に合わせる", "FitLifetime")],
)
SHAPES = dict(Point=dict(type="Point"), Circle=dict(type="Circle", radius=16, innerRadius=0),
              Rectangle=dict(type="Rectangle", width=32, height=16))


def nested(path, value):
    for key in reversed(path):
        value = {key: value}
    return value


def look(data, path):
    for key in path:
        data = data[key]
    return data


class BehaviorTree(QTreeWidget):
    """チェックはエミッターの一時表示。保存データには影響しない。"""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)
        self.itemClicked.connect(self.pick)
        self.itemChanged.connect(self.check)
        rows(self)

    def populate(self, s):
        self.blockSignals(True)
        self.clear()
        selected = None
        active = s.mode == "Behavior"
        names = titles({b["id"]: b for b in s.doc.definition["behaviors"]})
        for b in s.doc.definition["behaviors"]:
            node = QTreeWidgetItem(self, [f"{names[b['id']]}   {b['duration']:g} 秒{'　ループ' if b['loop'] else ''}"])
            node.setData(0, ROLE, (b["id"], None))
            node.setToolTip(0, identity(b["id"], b))
            chosen = active and b["id"] == s.play.behavior
            if chosen:
                selected = node
            for e in b["emitters"]:
                child = QTreeWidgetItem(node, [e["id"]+("   加算" if e["blendMode"] == "Additive" else "")])
                child.setData(0, ROLE, (b["id"], e["id"]))
                if chosen:
                    child.setCheckState(0, Qt.CheckState.Checked if e["id"] in s.play.shown else Qt.CheckState.Unchecked)
                    child.setToolTip(0, "チェックを外すと、プレビューでだけ隠します")
                    if e["id"] == s.play.emitter:
                        selected = child
        self.expandAll()
        self.setCurrentItem(selected)
        self.blockSignals(False)

    def pick(self, item, _=0):
        s = self.window_.session
        if s and self.window_.ready():
            behavior, emitter = item.data(0, ROLE)
            fresh = s.mode != "Behavior" or s.play.behavior != behavior
            s.show_behavior(behavior, emitter)
            if not s.pinned:
                s.override = None
            if fresh:
                try:
                    s.play.start()
                except Problem as exc:
                    self.window_.statusBar().fail(exc)
            self.window_.refresh()

    def check(self, item):
        s = self.window_.session
        key = item.data(0, ROLE)[1]
        if not key:
            return
        s.play.solo = None
        (s.play.hidden.discard if item.checkState(0) == Qt.CheckState.Checked else s.play.hidden.add)(key)
        self.window_.playback.sync()
        self.window_.preview.request()

    def menu(self, pos, anchor=None):
        s = self.window_.session
        if not s or not s.play or not self.window_.ready():
            return
        item = self.itemAt(pos) if pos is not None else self.currentItem()
        behavior, emitter = item.data(0, ROLE) if item else (None, None)
        menu = QMenu(self)
        rows = [("挙動を追加…", "add")]
        if behavior:
            rows.append(("エミッターを追加…", "emit"))
            rows += [("改名…", "rename"), ("複製…", "copy"), ("上へ", "up"), ("下へ", "down"), ("削除", "remove")]
        if emitter:
            rows += [("別の挙動へ複製…", "send"), ("ソロ解除" if s.play.solo == emitter else "ソロ", "solo")]
        for title, code in rows:
            action = menu.addAction(title)
            action.setEnabled(code == "solo" or not s.doc.readonly)
            action.triggered.connect(lambda _, k=code: self.run(k, behavior, emitter))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()) if anchor else self.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def run(self, action, behavior=None, emitter=None):
        try:
            self.perform(action, behavior, emitter)
        except InterruptedError:
            pass
        except (Problem, ValueError) as exc:
            self.window_.statusBar().fail(exc)

    def ask_names(self, known, *values):
        """挙動の ID、名前、説明を入力する。"""
        dialog = NameDialog(self.window_, "挙動", same_id(known, "挙動"), *values)
        if not dialog.exec():
            raise InterruptedError
        return dialog.values()

    def perform(self, action, behavior, emitter):
        w = self.window_
        s = w.session
        if action == "solo":
            s.show_behavior(behavior, emitter)
            s.play.solo = None if s.play.solo == emitter else emitter
            w.refresh()
            return
        kind = "Emitter" if emitter else "Behavior"
        ref = dict(behaviorId=behavior) | (dict(emitterId=emitter) if emitter else {})

        def name(title, initial=""):
            text = input_text(title, w, initial)
            if not re.fullmatch("[A-Za-z0-9_-]+", text):
                raise ValueError("半角英数字、ハイフン、アンダースコアを使用してください")
            return text

        behaviors = {b["id"]: b for b in s.doc.definition["behaviors"]}
        shown = None
        if action == "add":
            key, text, memo = self.ask_names(behaviors)
            shown = key, None
            op = dict(type="AddBehavior", behavior=dict(id=key, name=text, memo=memo))
        elif action in ("rename", "copy") and not emitter:
            old, renaming = behaviors[behavior], action == "rename"
            before = old.get("name", "") if renaming else "", old.get("memo", "")
            key, *after = self.ask_names(behaviors, behavior if renaming else "", *before, behavior if renaming else None)
            shown = key, None
            op = [dict(type=("Rename" if renaming else "Duplicate")+kind, **ref, newId=key)]*(key != behavior)
            if op or tuple(after) != before:
                op.append(dict(type="SetBehavior", behaviorId=key, values=dict(zip(("name", "memo"), after))))
            else:
                return
        elif action == "emit":
            if not s.doc.nodes:
                raise ValueError("先にパーツを追加してください")
            part = ask("発生させるパーツ", w, list(s.doc.nodes))
            shown = behavior, name("エミッターの名前", part)
            op = dict(type="AddEmitter", behaviorId=behavior, emitter=dict(id=shown[1], elementId=part))
        elif action in ("rename", "copy"):
            new = name("新しい名前", emitter)
            shown = behavior, new
            op = dict(type=("Rename" if action == "rename" else "Duplicate")+kind, **ref, newId=new)
        elif action == "send":
            others = {text: key for key, text in titles(behaviors).items() if key != behavior}
            if not others:
                raise ValueError("複製先の挙動がありません")
            shown = others[ask("複製先の挙動", w, list(others))], name("新しい名前", emitter)
            op = dict(type="DuplicateEmitter", **ref, targetBehaviorId=shown[0], newId=shown[1])
        elif action in ("up", "down"):
            rows = s.doc.definition["behaviors"]
            if emitter:
                rows = next(b for b in rows if b["id"] == behavior)["emitters"]
            index = [r["id"] for r in rows].index(emitter or behavior)+(1 if action == "down" else -1)
            if not 0 <= index < len(rows):
                return
            op = dict(type="Reorder"+kind, **ref, index=index)
        else:
            op = dict(type="Remove"+kind, **ref)
        if w.operate(op) and shown:
            s.show_behavior(*shown)
            w.refresh()


class Number(CompactNumber):
    def __init__(self, low=-BIG, high=BIG, decimals=4, suffix=""):
        super().__init__()
        self.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.setDecimals(decimals)
        self.setRange(low, high)
        self.setKeyboardTracking(False)
        self.setMinimumSize(36, 24)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setSuffix(suffix)

    def wheelEvent(self, event):
        # 設定欄をスクロールしただけで値が変わらないようにする。
        event.ignore()


class Choice(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


class Scrub(QLabel):
    """項目名の左右ドラッグで値を変える。押してから離すまでを 1 回の変更とする。"""
    dragged = Signal(int)
    finished = Signal(bool)

    def __init__(self, title):
        super().__init__(title)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip("左右ドラッグで値を変更")
        self.start = None
        self.moved = False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start, self.moved = event.position().x(), False

    def mouseMoveEvent(self, event):
        if self.start is not None:
            delta = int((event.position().x()-self.start)/4)
            if delta or self.moved:
                self.moved = True
                self.dragged.emit(delta)

    def mouseReleaseEvent(self, event):
        if self.start is not None and event.button() == Qt.MouseButton.LeftButton:
            self.start = None
            self.finished.emit(self.moved)


class Curve(QWidget):
    """寿命変化のグラフ。拡縮は点の上下左右、色は左右のドラッグで変更する。"""
    staged = Signal(list)
    finished = Signal(bool)

    def __init__(self, color):
        super().__init__()
        self.color = color
        self.keys, self.active, self.top = [], None, 1.15
        self.setFixedHeight(34 if color else 84)

    def show_keys(self, keys):
        self.keys = keys
        if self.active is None and not self.color:
            self.top = max([1.]+[k["value"] for k in keys])*1.15
        self.update()

    def point(self, key):
        y = self.height()/2 if self.color else self.height()-4-key["value"]/self.top*(self.height()-8)
        return QPointF(5+key["time"]*(self.width()-10), y)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), theme.color("field"))
        t = np.linspace(0, 1, 65)
        values = over_life(self.keys, t, self.color)
        if self.color:
            for x in range(0, self.width(), 8):
                for y in range(0, self.height(), 8):
                    painter.fillRect(x, y, 8, 8, QColor("#ccd6e2" if (x+y)//8 % 2 else "#7d91a5"))
            gradient = QLinearGradient(5, 0, self.width()-5, 0)
            for at, rgba in zip(t, np.broadcast_to(values, (len(t), 4))):
                gradient.setColorAt(float(at), QColor.fromRgbF(*(float(min(1, max(0, v))) for v in rgba)))
            painter.fillRect(self.rect(), gradient)
        else:
            painter.setPen(QPen(theme.color("accent"), 2))
            line = np.broadcast_to(values, (len(t), 1))[:, 0]
            painter.drawPolyline([self.point(dict(time=float(a), value=float(v))) for a, v in zip(t, line)])
        painter.setPen(QPen(QColor("#13181F"), 1))
        painter.setBrush(QColor("#FFB454"))
        for key in self.keys:
            painter.drawEllipse(self.point(key), 4, 4)
        painter.end()

    def mousePressEvent(self, event):
        near = [((self.point(k)-event.position()).manhattanLength(), i) for i, k in enumerate(self.keys)]
        if event.button() == Qt.MouseButton.LeftButton and near and min(near)[0] < 12:
            self.active, self.original, self.moved = min(near)[1], self.keys, False

    def mouseMoveEvent(self, event):
        if self.active is None:
            return
        keys = [dict(k) for k in self.original]
        key = keys[self.active]
        # 隣のキーを越えないようにし、並べ替えと時刻の重複を防ぐ。
        low = keys[self.active-1]["time"]+.001 if self.active else 0
        high = keys[self.active+1]["time"]-.001 if self.active+1 < len(keys) else 1
        time = min(high, max(low, (event.position().x()-5)/max(1, self.width()-10)))
        key["time"] = round(time, 4)
        if not self.color:
            key["value"] = round(max(0, (self.height()-4-event.position().y())/(self.height()-8)*self.top), 3)
        self.moved = True
        self.staged.emit(keys)

    def mouseReleaseEvent(self, event):
        if self.active is not None and event.button() == Qt.MouseButton.LeftButton:
            self.active = None
            self.finished.emit(self.moved)


class Rows(QWidget):
    """少数の行を持つ表。編集するたびに全行をまとめて通知する。"""
    edited = Signal(list)

    def __init__(self, columns, fresh):
        super().__init__()
        self.columns, self.fresh = columns, fresh
        self.rows = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, len(columns))
        self.table.setHorizontalHeaderLabels([c[0] for c in columns])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.itemChanged.connect(self.emit_rows)
        layout.addWidget(self.table)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        for title, callback in (("＋ 追加", self.add), ("－ 削除", self.remove)):
            button = QPushButton(title)
            button.clicked.connect(callback)
            bar.addWidget(button)

    def show_rows(self, rows):
        if rows == self.rows and self.table.rowCount() == len(rows) and not self.stale():
            return
        self.rows = rows
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, (_, key, kind) in enumerate(self.columns):
                value = row.get(key, "Linear")
                if kind == "ease":
                    box = Choice()
                    box.addItems(EASES)
                    box.setCurrentText(value)
                    box.activated.connect(self.emit_rows)
                    self.table.setCellWidget(i, j, box)
                    continue
                item = QTableWidgetItem(value if kind == "color" else f"{value:.10g}")
                if kind == "color":
                    sample = QColor(opaque(value))
                    item.setBackground(sample)
                    item.setForeground(QColor("black" if sample.lightness() > 127 else "white"))
                self.table.setItem(i, j, item)
            self.table.setRowHeight(i, 24)
        self.table.setFixedHeight(38+24*max(1, min(6, len(rows))))
        self.table.blockSignals(False)

    def stale(self):
        try:
            return self.values() != self.rows
        except ValueError:
            return True

    def values(self):
        result = []
        for i in range(self.table.rowCount()):
            row = {}
            for j, (title, key, kind) in enumerate(self.columns):
                if kind == "ease":
                    # 既定の Linear は保存時に省略されるため、ここでも指定しない。
                    if self.table.cellWidget(i, j).currentText() != "Linear":
                        row[key] = self.table.cellWidget(i, j).currentText()
                    continue
                text = self.table.item(i, j).text().strip()
                if kind == "color":
                    if not valid(text):
                        raise ValueError(NOTATION)
                    row[key] = canonical(text)
                else:
                    low, high, whole = kind
                    number = float(text)
                    if not low <= number <= high:
                        raise ValueError(f"{title}は {low:g}～{high:g} です")
                    row[key] = int(number) if whole else number
            result.append(row)
        return sorted(result, key=lambda r: r["time"])

    def emit_rows(self, *_):
        try:
            rows = self.values()
        except ValueError as exc:
            self.show_rows(self.rows)
            self.window().statusBar().fail(exc)
            return
        self.edited.emit(rows)

    def add(self):
        row = self.fresh(self.rows)
        if row:
            self.edited.emit(sorted([*self.rows, row], key=lambda r: r["time"]))

    def remove(self):
        chosen = {i.row() for i in self.table.selectedIndexes()} or {len(self.rows)-1}
        self.edited.emit([r for i, r in enumerate(self.rows) if i not in chosen])


class Settings(QWidget):
    """選択中の挙動またはエミッターの設定。変更した末端の項目だけを操作にする。"""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.s = self.chosen = None
        self.loading = self.reset = False
        self.readers = {"behavior": [], "emitter": []}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(wordWrap=True)
        outer.addWidget(self.title)
        self.pages = {}
        for kind in self.readers:
            self.kind = kind
            page = QWidget()
            self.page = QVBoxLayout(page)
            self.page.setContentsMargins(0, 0, 0, 0)
            outer.addWidget(page)
            self.pages[kind] = page
            getattr(self, "build_"+kind)()

    # 入力部品の組み立て

    def form(self, title, opened=True):
        layout = QFormLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        section(self.page, title, opened).addLayout(layout)
        return layout

    def named(self, widget, path):
        """設定の項目名で部品を特定できるようにする。"""
        widget.setObjectName(".".join(path))
        return widget

    def label(self, title, field, path, step, paired=False):
        mark = Scrub(title)

        def drag(delta):
            if self.s.doc.readonly:
                return
            data = look(self.data(self.s.doc), path)

            def move(value):
                return min(field.maximum(), max(field.minimum(), round(value+delta*step, 6)))

            self.stage(path, {k: move(v) for k, v in data.items()} if paired else move(data))

        mark.dragged.connect(drag)
        mark.finished.connect(self.finish)
        return mark

    def number(self, form, title, path, low=-BIG, high=BIG, decimals=4, suffix="", step=1.):
        field = self.named(Number(low, high, decimals, suffix), path)
        field.editingFinished.connect(lambda: self.commit(path, field.value() if decimals else int(field.value())))
        self.readers[self.kind].append(lambda data: field.setValue(look(data, path)))
        form.addRow(self.label(title, field, path, step) if decimals else title, field)
        return field

    def pair(self, form, title, path):
        line = QHBoxLayout()
        for key in "xy":
            field = self.named(Number(), (*path, key))
            field.editingFinished.connect(lambda k=key, f=field: self.commit((*path, k), f.value()))
            self.readers[self.kind].append(lambda data, k=key, f=field: f.setValue(look(data, (*path, k))))
            line.addWidget(self.label(key.upper(), field, (*path, key), 1))
            line.addWidget(field, 1)
        form.addRow(title, line)

    def span(self, form, title, path, low=-BIG, high=BIG, decimals=4, step=1.):
        line = QHBoxLayout()
        line.setSpacing(2)
        first, last = (self.named(Number(low, high, decimals), (*path, k)) for k in ("min", "max"))
        same = self.named(QCheckBox("固定値"), (*path, "same"))
        same.setToolTip("最小と最大を同じ値に揃えます")
        opened = None

        def commit(changed):
            nonlocal opened
            a, b = first.value(), last.value()
            if same.isChecked():
                b = a
            elif a > b:
                a, b = (a, a) if changed is first else (b, b)
            opened = None if same.isChecked() else dict(min=a, max=b)
            self.commit(path, dict(min=a, max=b))

        def toggle(on):
            nonlocal opened
            opened = None if on else dict(min=first.value(), max=last.value())
            last.setEnabled(not on)
            if on:
                commit(first)

        def read(data):
            nonlocal opened
            value = look(data, path)
            first.setValue(value["min"])
            last.setValue(value["max"])
            # 「固定値」を外した直後は、同じ値でも入力できる状態を保つ。
            if self.reset or value != opened:
                opened = None
            same.setChecked(value["min"] == value["max"] and opened is None)
            last.setEnabled(not same.isChecked())

        for field in (first, last):
            field.editingFinished.connect(lambda f=field: commit(f))
        same.clicked.connect(toggle)
        self.readers[self.kind].append(read)
        for widget, stretch in ((first, 1), (QLabel("～"), 0), (last, 1), (same, 0)):
            line.addWidget(widget, stretch)
        form.addRow(self.label(title, first, path, step, True), line)

    def choice(self, form, title, path, options, done=None):
        box = self.named(Choice(), path)
        for text, value in options:
            box.addItem(text, value)
        box.activated.connect(lambda i: done(box.itemData(i)) if done else self.commit(path, box.itemData(i)))
        self.readers[self.kind].append(lambda data: box.setCurrentIndex(box.findData(look(data, path))))
        form.addRow(title, box)

    def colors(self, form):
        for key, title in (("min", "色　最小"), ("max", "色　最大")):
            line = QHBoxLayout()
            path = "initial", "color", key
            field = self.named(QLineEdit(), path)
            field.setMaxLength(9)
            button = ColorButton("色を選択")
            button.setFixedWidth(24)

            def commit(f=field, p=path):
                if not valid(f.text()):
                    self.window_.statusBar().fail(NOTATION)
                    self.refresh()
                    return
                self.commit(p, canonical(f.text()))

            def choose(_=None, f=field, done=commit):
                color = dialogs.choose_color(self, "初期色", QColor(*rgba(f.text()).tolist()), alpha=True)
                if color:
                    f.setText(hex_color(color.getRgb()))
                    done()

            def read(data, f=field, b=button, p=path):
                value = look(data, p)
                f.setText(value)
                b.set_color(value)

            field.editingFinished.connect(commit)
            button.clicked.connect(choose)
            self.readers[self.kind].append(read)
            line.addWidget(button)
            line.addWidget(field, 1)
            form.addRow(title, line)

    def rows(self, form, path, columns, fresh):
        table = self.named(Rows(columns, fresh), path)
        table.edited.connect(lambda rows: self.commit(path, rows))
        self.readers[self.kind].append(lambda data: table.show_rows(look(data, path)))
        form.addRow(table)

    def life(self, form, title, path, color):
        graph = self.named(Curve(color), (*path, "graph"))
        graph.staged.connect(lambda keys: self.stage(path, keys))
        graph.finished.connect(self.finish)
        self.readers[self.kind].append(lambda data: graph.show_keys(look(data, path)))
        form.addRow(QLabel(title))
        form.addRow(graph)

        def fresh(keys):
            taken = {k["time"] for k in keys}
            # 両端を先に埋め、以降は間隔が最も広い場所の中央に置く。
            if not {0, 1} <= taken:
                at = 0 if 0 not in taken else 1
            else:
                times = sorted(taken)
                at = round(max((b-a, (a+b)/2) for a, b in zip(times, times[1:]))[1], 4)
            if at in taken:
                return None
            value = np.broadcast_to(over_life(keys, np.array([float(at)]), color), (1, 4 if color else 1))[0]
            return dict(time=at, value=hex_color(np.floor(value*255+.5))
                        if color else round(float(value[0]), 4))

        self.rows(form, path, [("割合", "time", (0, 1, False)),
                               ("色" if color else "倍率", "value", "color" if color else (0, BIG, False)),
                               ("Ease", "ease", "ease")], fresh)

    # 各ページの内容

    def build_behavior(self):
        form = self.form("挙動")
        self.number(form, "1 周期", ("duration",), .001, 600, 3, " 秒", .05)
        loop = self.named(QCheckBox("ループ"), ("loop",))
        loop.clicked.connect(lambda on: self.commit(("loop",), on))
        self.readers[self.kind].append(lambda data: loop.setChecked(data["loop"]))
        form.addRow(loop)
        self.number(form, "開始時の経過", ("warmupTime",), 0, 600, 3, " 秒", .05)
        self.choice(form, "粒子の基準", ("simulationSpace",), CHOICES["simulationSpace"])
        self.choice(form, "乱数", ("random", "mode"), CHOICES["random"])
        self.number(form, "固定の値", ("random", "seed"), 0, 2147483647, 0)
        self.summary = QLabel(wordWrap=True)
        form.addRow(self.summary)

    def build_emitter(self):
        form = self.form("対象")
        self.part = self.named(Choice(), ("elementId",))
        self.part.activated.connect(lambda i: self.commit(("elementId",), self.part.itemText(i)))
        form.addRow("パーツ", self.part)
        self.choice(form, "合成", ("blendMode",), CHOICES["blendMode"])
        self.choice(form, "向き", ("orientation",), CHOICES["orientation"])

        form = self.form("密度")
        self.number(form, "毎秒の数", ("emission", "rate"), 0, 100000, step=.5)
        self.number(form, "開始", ("emission", "startTime"), 0, 600, 3, " 秒", .02)
        line = QHBoxLayout()
        self.until = QCheckBox("最後まで")
        self.end = self.named(Number(0, 600, 3, " 秒"), ("emission", "endTime"))
        self.until.clicked.connect(lambda on: self.commit(
            ("emission", "endTime"), None if on else self.s.play.definition()["duration"]))
        self.end.editingFinished.connect(lambda: None if self.until.isChecked() else
                                         self.commit(("emission", "endTime"), self.end.value()))
        line.addWidget(self.end, 1)
        line.addWidget(self.until)
        self.until.setToolTip("1 周期の最後まで発生を続けます")
        form.addRow("終了", line)
        form.addRow(QLabel("一斉発生"))
        self.rows(form, ("emission", "bursts"),
                  [("時刻（秒）", "time", (0, 600, False)), ("個数", "count", (1, 100000, True))],
                  lambda rows: dict(time=0, count=10))

        form = self.form("発生位置")
        self.pair(form, "ずれ", ("offset",))
        self.choice(form, "形", ("shape", "type"), CHOICES["shape"],
                    lambda kind: self.commit(("shape",), SHAPES[kind]) if self.data()["shape"]["type"] != kind else None)
        self.sizes = {}
        for kind, key, title in (("Circle", "radius", "半径"), ("Circle", "innerRadius", "内側の半径"),
                                 ("Rectangle", "width", "幅"), ("Rectangle", "height", "高さ")):
            field = self.named(Number(0), ("shape", key))
            field.editingFinished.connect(lambda k=key, f=field: self.resize_shape(k, f.value()))
            form.addRow(title, field)
            self.sizes[kind, key] = form, field

        form = self.form("寿命・初速")
        self.span(form, "寿命", ("initial", "lifetime"), .001, 60, 3, .02)
        self.span(form, "初速", ("initial", "speed"), 0)

        form = self.form("向き・力")
        self.choice(form, "進む向き", ("initial", "directionMode"), CHOICES["directionMode"])
        self.number(form, "方向", ("initial", "direction"), suffix="°")
        self.number(form, "広がり ±", ("initial", "spread"), 0, 180, suffix="°")
        self.pair(form, "重力・風", ("forces", "gravity"))
        self.span(form, "減衰", ("forces", "drag"), 0, step=.05)
        self.span(form, "放射", ("forces", "radialAcceleration"))
        self.span(form, "回転力", ("forces", "tangentialAcceleration"))

        form = self.form("角度・拡縮・色")
        self.span(form, "角度", ("initial", "rotation"))
        self.span(form, "毎秒回転", ("initial", "angularVelocity"))
        self.span(form, "拡縮", ("initial", "scale"), 0, step=.02)
        self.colors(form)

        form = self.form("寿命変化")
        self.life(form, "拡縮", ("scaleOverLife",), False)
        self.life(form, "色", ("colorOverLife",), True)

        form = self.form("アニメーション")
        self.motion = self.named(Choice(), ("animation", "name"))
        self.motion.activated.connect(lambda i: self.commit(
            ("animation",), dict(self.data()["animation"] or dict(mode="Once", speed=1, randomStart=False),
                                 name=self.motion.itemData(i)) if i else None))
        rows(self.motion.view())
        form.addRow("動き", self.motion)
        self.motion_mode = self.named(Choice(), ("animation", "mode"))
        for text, value in CHOICES["animation"]:
            self.motion_mode.addItem(text, value)
        self.motion_mode.activated.connect(lambda i: self.change_motion(mode=self.motion_mode.itemData(i)))
        form.addRow("再生", self.motion_mode)
        self.motion_speed = self.named(Number(.001, 1000, 4), ("animation", "speed"))
        self.motion_speed.editingFinished.connect(lambda: self.change_motion(speed=self.motion_speed.value()))
        form.addRow("速度", self.motion_speed)
        self.motion_random = self.named(QCheckBox("開始位置をばらす"), ("animation", "randomStart"))
        self.motion_random.clicked.connect(lambda on: self.change_motion(randomStart=on))
        form.addRow(self.motion_random)

    def resize_shape(self, key, value):
        shape = self.data()["shape"]
        if key not in shape:
            return
        shape = shape | {key: value}
        if key == "radius":
            shape["innerRadius"] = min(shape["innerRadius"], value)
        elif key == "innerRadius":
            shape["radius"] = max(shape["radius"], value)
        self.commit(("shape",), shape)

    def change_motion(self, **values):
        use = self.data()["animation"]
        if use:
            self.commit(("animation",), use | values)

    # 表示と変更

    def data(self, doc=None):
        play = self.s.play
        return play.emitter_of(doc) if play.emitter else play.definition(doc)

    def show_session(self, session):
        chosen = session, session.play.behavior, session.play.emitter
        self.reset = self.chosen != chosen
        self.chosen, self.s = chosen, session
        self.refresh()
        self.reset = False

    def refresh(self):
        play = self.s.play
        kind = "emitter" if play.emitter else "behavior"
        for name, page in self.pages.items():
            page.setVisible(name == kind)
            page.setEnabled(not self.s.doc.readonly)
        self.title.setText(play.behavior+(f" › {play.emitter}" if play.emitter else ""))
        data = self.data()
        self.loading = True
        try:
            for read in self.readers[kind]:
                read(data)
            getattr(self, "read_"+kind)(data)
        finally:
            self.loading = False

    def read_behavior(self, data):
        self.summary.setText(f"エミッター {len(data['emitters'])}　粒子の見積もり {estimate(data)}")

    def read_emitter(self, data):
        self.part.clear()
        self.part.addItems(list(self.s.doc.nodes))
        self.part.setCurrentText(data["elementId"])
        end = data["emission"]["endTime"]
        self.until.setChecked(end is None)
        self.end.setEnabled(end is not None)
        self.end.setValue(self.s.play.definition()["duration"] if end is None else end)
        for (kind, key), (form, field) in self.sizes.items():
            form.setRowVisible(field, data["shape"]["type"] == kind)
            field.setValue(data["shape"].get(key, 0))
        # 別のパーツを対象とするアニメーションは選べない。
        motions = {n: a for n, a in self.s.doc.animations.items() if all(r["elementId"] == data["elementId"] for r in a["tracks"])}
        use = data["animation"]
        self.motion.clear()
        self.motion.addItem("なし", None)
        for name, text in titles(motions).items():
            self.motion.addItem(text, name)
            self.motion.setItemData(self.motion.count()-1, identity(name, motions[name]), Qt.ItemDataRole.ToolTipRole)
        self.motion.setCurrentIndex(self.motion.findData(use["name"]) if use else 0)
        current(self.motion, MOTION)
        self.motion_mode.setEnabled(bool(use))
        self.motion_speed.setEnabled(bool(use) and use["mode"] != "FitLifetime")
        self.motion_random.setEnabled(bool(use) and use["mode"] == "Loop")
        if use:
            self.motion_mode.setCurrentIndex(self.motion_mode.findData(use["mode"]))
            self.motion_speed.setValue(use["speed"])
            self.motion_random.setChecked(use["randomStart"])

    def operation(self, path, value):
        play = self.s.play
        ref = dict(emitterId=play.emitter) if play.emitter else {}
        return dict(type="SetEmitter" if play.emitter else "SetBehavior", behaviorId=play.behavior, **ref,
                    values=nested(path, value))

    def commit(self, path, value):
        if self.loading or not self.s or self.s.mode != "Behavior" or self.s.doc.readonly:
            return
        data = self.data(self.s.doc)
        if merge(data, nested(path, value)) == data:
            return
        if not self.window_.operate(self.operation(path, value)):
            self.reset = True
            self.refresh()
            self.reset = False

    def stage(self, path, value):
        try:
            self.s.stage_operations([self.operation(path, value)])
        except Problem as exc:
            self.window_.statusBar().fail(exc)
            return
        self.refresh()
        self.window_.playback.display()
        self.window_.preview.request()

    def finish(self, moved):
        if not moved or not self.s:
            return
        try:
            self.s.commit()
        except Problem as exc:
            self.s.cancel()
            self.window_.statusBar().fail(exc)
        self.window_.refresh()
