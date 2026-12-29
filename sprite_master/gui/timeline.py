"""可視セルだけを問い合わせるタイムラインと再生操作。"""

from copy import deepcopy
import math
import time

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer
from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QTableView, QVBoxLayout, QWidget,
)

from ..adapters.workspace import safe
from ..core.model import Problem
from ..core.palettes import title, titles
from ..core.motion import CONTINUOUS, FIELDS, as_key, base, duration, evaluate, track, value
from ..core.states import rename_marker, users
from .asking import choose, decision_buttons
from .inspector import snap_transform
from .key_editor import DIRECTIONS, EASES, NUMBERS, KeyEditor
from .tools import ask, input_text
from . import theme
from .naming import NameDialog, same_id
from .panels import low_list
from .tips import KEYS, MOTIONS, current, describe, identity, rows

LABEL = dict(zip(FIELDS, "位置 回転 拡縮 乗算色 サイズ 画像 表示 左右反転 上下反転 優先度".split()))


ARROWS = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down)


def fields(doc):
    return [p for p in FIELDS if not (doc.particle and p == "priority")]


def event_tip(event):
    """イベントの説明。時刻は置き場所で分かるため、名前と値だけを示す。"""
    return f"name: {event['name']}\nvalue: {event['value'] or '（なし）'}"


def key_tip(prop, key):
    """キーの説明。値と、前のキーからの動き方を、右下の欄と同じ言葉で示す。"""
    now = value(prop, key)
    if prop in NUMBERS:
        axes, decimals, _ = NUMBERS[prop]
        names = {"width": "幅", "height": "高さ"}
        texts = [(f"{names.get(axis, label)} " if axis else "")
                 + (f"{round(now[axis] if axis else now, decimals):.{decimals}f}".rstrip("0").rstrip(".") if decimals else str(now))
                 for axis, label, _ in axes]
        text = "　".join(texts)+("°" if prop == "rotation" else "")
    elif prop == "image":
        text = now or "画像なし"
    else:
        text = now if prop == "color" else "オン" if now else "オフ"
    lines = [f"{LABEL[prop]}: {text}"]
    if prop == "rotation":
        lines.append(f"方向: {next(name for name, code in DIRECTIONS if code == key.get('direction', 0))}")
    if prop in CONTINUOUS:
        lines.append(f"Ease: {key.get('ease', 'Step' if prop == 'size' else 'Linear')}")
    return "\n".join(lines)


def combo(items):
    widget = QComboBox()
    widget.addItems(items)
    return widget


# 下段の既定の高さ（レイアウトの番号ごと）と、下限
HEIGHTS = {2: 230, 3: 260}
LOWEST = 130


class Cells(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.rows = [(None, None)]
        self.keys = {}
        self.active = None              # 選択中の（要素, 項目）
        self.end = self.head = 0
        self.span = 61

    def populate(self, s, mode):
        self.beginResetModel()
        anim = s.doc.animations[s.animation]
        self.end = duration(anim)
        self.head = int(s.frame)
        self.span = max(61, self.end+31, self.head+31)
        self.keys = {}
        self.rows = [(None, None)]
        for e in anim.get("events", []):
            self.keys.setdefault((0, e["frame"]), []).append(e)
        rows = {r["elementId"]: r for r in anim["tracks"]}
        # パーティクルのアニメーションはパーツ 1 件だけを対象とする。
        for key in dict.fromkeys([*([s.selected] if s.doc.particle and s.selected else s.doc.nodes), *rows]):
            if mode == 1 and key != s.selected:
                continue
            row = rows.get(key, {})
            for prop in fields(s.doc):
                if not mode and prop not in row and key != s.selected:
                    continue
                index = len(self.rows)
                self.rows.append((key, prop))
                for k in row.get(prop, []):
                    self.keys[index, k["frame"]] = k
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return self.span

    def headerData(self, section, orientation, role):
        if role == Qt.ItemDataRole.DisplayRole:
            if orientation == Qt.Orientation.Horizontal:
                return str(section)
            key, prop = self.rows[section]
            return f"{key}  /  {LABEL[prop]}" if key else "アニメーションイベント"

    def data(self, index, role):
        r, f = index.row(), index.column()
        k = self.keys.get((r, f))
        if role == Qt.ItemDataRole.DisplayRole and k:
            return "◆" if r else str(len(k))
        if role == Qt.ItemDataRole.ToolTipRole and k:
            if not r:
                return "\n\n".join(map(event_tip, k))
            return key_tip(self.rows[r][1], k)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignCenter
        if role == Qt.ItemDataRole.ForegroundRole and k:
            return theme.color("event" if not r else "key_active" if self.rows[r] == self.active else "key")
        if role == Qt.ItemDataRole.BackgroundRole:
            return theme.color("cell_head" if f == self.head else "cell_past" if f > self.end else
                         "cell_five" if f % 5 == 0 else "cell")


class Grid(QTableView):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.horizontalHeader().setMinimumSectionSize(16)
        self.horizontalHeader().setDefaultSectionSize(32)
        self.horizontalHeader().setFixedHeight(24)
        self.verticalHeader().setMinimumSectionSize(16)
        self.verticalHeader().setDefaultSectionSize(22)
        self.setObjectName("timeline")

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Space:
            if not e.isAutoRepeat():
                self.panel.run("play")
            return
        super().keyPressEvent(e)
        if e.key() in ARROWS:
            self.panel.pick(self.currentIndex())

    def mousePressEvent(self, e):
        index = self.indexAt(e.position().toPoint())
        self.drag = None
        if e.button() == Qt.MouseButton.LeftButton and index.isValid() and index.row() and (
                index.row(), index.column()) in self.panel.model.keys:
            selected = self.panel.selected()
            if not e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.drag = index.column(), selected if index in self.selectedIndexes() else []
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        dst = self.indexAt(e.position().toPoint())
        drag = getattr(self, "drag", None)
        self.drag = None
        super().mouseReleaseEvent(e)
        if drag and dst.isValid() and dst.column() != drag[0]:
            records = drag[1] or self.panel.original
            if records:
                self.panel.run("drag", records, dst.column()-drag[0],
                               bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier))


class Grip(QWidget):
    """タイムラインの上端。上下にドラッグして高さを変え、ダブルクリックで既定に戻す。"""

    def __init__(self, panel):
        super().__init__(objectName="grip")
        self.panel, self.start = panel, None
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(6)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setToolTip("上下にドラッグすると、タイムラインの高さが変わります\nダブルクリックで、元の高さに戻します")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.start = event.globalPosition().y(), self.panel.height()

    def mouseMoveEvent(self, event):
        if self.start:
            y, height = self.start
            self.panel.resize_to(round(height+y-event.globalPosition().y()))

    def mouseReleaseEvent(self, event):
        self.start = None

    def mouseDoubleClickEvent(self, event):
        self.start = None
        self.panel.resize_to(None)


class Timeline(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.s = None
        self.signature = None
        self.buffer = self.original = []
        self.cell = None, "position"            # 右下の欄で編集している要素と項目
        self.shown = self.target = None         # 欄を読み込んだときの選択状態と、書き込み先
        self.draft = False                      # キーを追加する前に入力した値が残っているか
        self.playing = False
        self.timer = QTimer(self, interval=16)
        self.timer.timeout.connect(self.tick)
        self.heights = {}                       # 利用者が変えた高さ。レイアウトの番号ごとに持つ
        self.grip = Grip(self)
        self.log = QPlainTextEdit(window)
        self.log.setWindowFlag(Qt.WindowType.Window)
        self.log.setWindowTitle("イベントログ")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.names = combo([])
        self.names.setObjectName("motions")
        self.names.setMinimumWidth(140)
        self.names.activated.connect(self.select_animation)
        rows(self.names.view())
        bar.addWidget(self.names)
        self.create_button = QPushButton("＋ アニメーション作成")
        self.create_button.clicked.connect(lambda: self.run("create"))
        bar.addWidget(self.create_button)
        self.empty = QLabel("アニメーション未選択")
        bar.addWidget(self.empty, 1)
        self.frame = QDoubleSpinBox()
        self.frame.setDecimals(3)
        self.frame.setRange(0, 2147483647)
        self.frame.setKeyboardTracking(False)
        self.frame.valueChanged.connect(self.seek)
        self.play = QPushButton("▶")
        self.play.clicked.connect(lambda: self.run("play"))
        bar.addWidget(self.play)
        bar.addWidget(self.frame)
        self.length = QLabel()
        bar.addWidget(self.length)
        self.speed = combo(["0.1", "0.25", "0.5", "1", "2", "4"])
        self.speed.setCurrentIndex(3)
        bar.addWidget(self.speed)
        self.loop = QCheckBox("ループ")
        self.auto = QCheckBox("自動キー")
        self.onion = QCheckBox("残像")
        self.onion.toggled.connect(self.onion_changed)
        self.plain = QCheckBox("絵だけ再生")
        self.plain.setChecked(window.preview.plain)
        self.plain.toggled.connect(self.plain_changed)
        self.auto.clicked.connect(lambda v: setattr(self.s, "auto_key", v))
        self.loop.clicked.connect(self.loop_changed)
        for widget in (self.loop, self.auto, self.onion, self.plain):
            bar.addWidget(widget)
        self.filter = combo(["キーあり＋選択", "選択のみ", "全項目"])
        self.filter.activated.connect(lambda: self.sync(force=True))
        bar.addWidget(self.filter)
        self.event_buttons = []
        for title, code in [("＋キー追加", "add"), ("イベント", "event"), ("ログ", "log")]:
            button = self.button(bar, title, code)
            if code != "add":
                self.event_buttons.append(button)
        self.playback = [bar.itemAt(i).widget() for i in range(3, bar.count())]
        self.fold_button = window.fold_button()
        bar.addWidget(self.fold_button)
        self.body = QWidget()
        layout.addWidget(self.body, 1)
        group = QHBoxLayout(self.body)
        group.setContentsMargins(0, 0, 0, 0)
        self.model = Cells()
        self.grid = Grid(self)
        self.grid.setModel(self.model)
        self.grid.clicked.connect(self.pick)
        self.grid.pressed.connect(self.press)
        self.grid.selectionModel().selectionChanged.connect(lambda *_: self.count_keys())
        self.grid.doubleClicked.connect(lambda i: self.run("edit" if i.row() else "event"))
        self.grid.horizontalHeader().sectionClicked.connect(self.seek)
        self.grid.verticalHeader().sectionClicked.connect(
            lambda row: None if row else self.pick(self.model.index(0, int(self.s.frame))))
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self.menu)
        group.addWidget(self.grid, 1)
        side = QVBoxLayout()
        from PySide6.QtWidgets import QScrollArea
        controls = QScrollArea()
        controls.setWidgetResizable(True)
        controls.setFixedWidth(248)       # 欄の文字が切れない幅
        form = QWidget()
        form.setLayout(side)
        side.setContentsMargins(2, 2, 2, 2)
        controls.setWidget(form)
        group.addWidget(controls)
        self.caption = QLabel("キーを選択")
        self.editor = KeyEditor()
        self.editor.changed.connect(self.write)
        self.editor.error.connect(lambda text: window.statusBar().fail(text))
        for field in (self.caption, self.editor):
            field.setMaximumWidth(240)
            side.addWidget(field)
        self.add_key = self.button(side, "キーを追加", "write")
        self.remove_keys = self.button(side, "キーを削除", "remove")
        # 「アニメーションイベント」の行を選んでいる間だけ、キーの欄の代わりに全件を並べる
        self.events, self.listed, self.picked = low_list(), None, None
        self.events.setMinimumHeight(60)
        self.events.itemClicked.connect(lambda item: self.seek(item.data(Qt.ItemDataRole.UserRole)[0]))
        self.events.itemDoubleClicked.connect(self.edit_event)
        rows(self.events)
        side.addWidget(self.events, 1)
        side.addStretch()
        menu = window.menuBar().addMenu("アニメーション")
        for title, code in [("新規…", "create"), ("複製…", "duplicate"), ("改名…", "rename"),
                            ("削除…", "delete"), ("再生尺…", "duration"), ("再生・停止", "play"),
                            ("前のフレーム", "prev"), ("次のフレーム", "next"), ("残像設定…", "onion"),
                            ("トラックの付け替え…", "retarget"), ("フレーム挿入…", "insert"),
                            ("フレーム削除…", "frames"), ("左右反転コピー…", "mirror")]:
            menu.addAction(title).triggered.connect(lambda _, k=code: self.run(k))

    def button(self, layout, title, code):
        b = QPushButton(title)
        b.clicked.connect(lambda: self.run(code))
        layout.addWidget(b)
        return b

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setHeight(self.maximumHeight())
        return hint

    def sync(self, force=False):
        s = self.window.session
        if s is not self.s:
            if self.s:
                self.s.playing = False
            self.timer.stop()
            self.s = s
        self.setEnabled(bool(s))
        particle = bool(s and s.doc.particle)
        # 挙動の表示中は再生欄に場所を譲る。
        self.setVisible(self.window.layout_id != 4 and (not s or s.mode != "Behavior"))
        active = bool(s and s.animation in s.doc.animations)
        self.empty.setVisible(not active)
        self.create_button.setVisible(not active)
        for widget in self.playback:
            widget.setVisible(active and not (particle and widget in self.event_buttons))
        self.window.show_fold(self.fold_button, active)
        self.body.setVisible(active and not self.window.compact)
        if self.names.property("active") != active:
            self.names.setProperty("active", active)
            self.names.style().unpolish(self.names)
            self.names.style().polish(self.names)
        self.show_height()
        signature = (s, s and s.generation, s and s.animation, s and s.selected)
        if not force and self.signature == signature:
            return
        self.signature = signature
        self.names.clear()
        self.names.addItem("パーツ" if particle else "基本姿勢")
        shown = titles(s.doc.animations) if s else {}
        for name, text in shown.items():
            self.names.addItem(text, name)
            self.names.setItemData(self.names.count()-1, identity(name, s.doc.animations[name]), Qt.ItemDataRole.ToolTipRole)
        self.names.setCurrentIndex(self.names.findData(s.animation) if active else 0)
        current(self.names, MOTIONS)
        listing = self.window.animations
        listing.clear()
        if s:
            if not particle:
                listing.addItem("基本姿勢")
                listing.item(0).setFlags(listing.item(0).flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
            for name, text in shown.items():
                listing.addItem(f"{text}    {duration(s.doc.animations[name])} f")
                listing.item(listing.count()-1).setToolTip(identity(name, s.doc.animations[name]))
                listing.item(listing.count()-1).setData(Qt.ItemDataRole.UserRole, name)
            listing.setCurrentRow(self.names.currentIndex()-particle)
        for field in (self.auto, self.frame, self.loop, self.onion, self.plain, self.play, self.filter):
            field.setEnabled(active)
        if active:
            self.model.populate(s, self.filter.currentIndex())
            self.grid.setRowHidden(0, particle)
            self.restore_cell()
            self.auto.setChecked(s.auto_key)
            self.loop.setChecked(s.loop)
            self.play.setEnabled(bool(self.model.end))
            self.length.setText(f"/ {self.model.end} f  {self.model.end/60:.2f} 秒")
            self.display()
            self.inspect()
        else:
            self.length.clear()
            self.play.setText("▶")

    def show_height(self):
        opened = not self.body.isHidden()
        mode = self.window.layout_id
        self.grip.setVisible(opened and not self.isHidden())
        self.setMaximumHeight(self.heights.get(mode, HEIGHTS.get(mode, LOWEST)) if opened else 42)
        self.setMinimumHeight(LOWEST if opened else 42)
        self.updateGeometry()

    def resize_to(self, height):
        """高さを変える。None なら既定に戻す。上の領域は、部品が収まる高さより狭くしない。"""
        mode = self.window.layout_id
        if height is None:
            self.heights.pop(mode, None)
        else:
            columns = self.window.columns
            room = self.height()+columns.height()-max(columns.minimumSizeHint().height(), columns.minimumHeight())
            self.heights[mode] = max(LOWEST, min(height, room))
        self.show_height()

    def select_animation(self, index):
        if self.s and self.window.ready():
            name = self.names.itemData(index)
            if self.s.play and not name:
                self.s.show_part(self.s.selected)
            else:
                self.s.show_animation(name)
            self.signature = None
            if not self.s.pinned:
                self.s.override = None
            self.window.refresh()
        elif self.s:
            self.sync(force=True)

    def onion_changed(self, enabled):
        self.window.preview.onion = enabled
        self.window.preview.request()

    def plain_changed(self, enabled):
        self.window.preview.plain = enabled
        self.window.preview.update()

    def loop_changed(self, enabled):
        self.s.loop = enabled
        end = self.model.end
        anim = self.s.doc.animations.get(self.s.animation, {})
        if enabled and end and any(
            keys[-1]["frame"] == end and
            (p not in CONTINUOUS or keys[-1].get("ease", "Step" if p == "size" else "Linear") == "Step")
            for row in anim.get("tracks", []) for p in FIELDS if (keys := row.get(p))
        ):
            self.window.statusBar().showMessage("ループ中は終端の切り替えキーが表示されません")

    def display(self):
        self.frame.blockSignals(True)
        self.frame.setValue(self.s.frame)
        self.frame.blockSignals(False)
        self.model.head = int(self.s.frame)
        if self.model.head >= self.model.span-2:
            self.model.beginInsertColumns(QModelIndex(), self.model.span, self.model.head+30)
            self.model.span = self.model.head+31
            self.model.endInsertColumns()
        self.grid.viewport().update()
        self.play.setText("Ⅱ" if self.s.playing else "▶")
        if self.playing != self.s.playing:
            # 再生中は値が動き続けるため、止めてから編集する
            self.playing = self.s.playing
            self.inspect()
            self.window.preview.update()        # 「絵だけ再生」の表示を切り替える

    def seek(self, frame):
        if not self.s or not self.s.animation or not self.window.ready():
            return
        self.s.playing = False
        self.s.frame = min(max(0, frame), self.s.doc.project.get("limits", {}).get("maxDurationFrames", 216000))
        self.display()
        index = self.grid.currentIndex()
        if index.isValid() and index.column() != int(self.s.frame):
            # 欄に出ている時刻と、「キーを削除」の対象を揃える
            self.focus_cell()
        self.window.update_details()
        self.window.preview.request()
        self.inspect()

    def tick(self):
        if not self.s or not self.s.playing or not self.s.animation:
            self.timer.stop()
            self.play.setText("▶")
            if self.s and self.s.animation:
                self.display()
            return
        now = time.monotonic()
        for e in self.s.advance((now-self.last)*60*float(self.speed.currentText())):
            self.notify(e)
        self.last = now
        self.display()
        self.window.preview.request()
        if not self.s.playing:
            self.window.update_details()

    def notify(self, event):
        self.log.appendPlainText(f"{self.s.animation}  {event['frame']}  {event['name']}  {event['value']}")

    def selected(self):
        return [(self.model.rows[i.row()], self.model.keys[i.row(), i.column()])
                for i in self.grid.selectedIndexes() if i.row() and (i.row(), i.column()) in self.model.keys]

    def press(self, index):
        self.original = self.selected()

    def pick(self, index):
        if index.isValid():
            self.cell = self.model.rows[index.row()]
            self.seek(index.column())

    def location(self):
        return self.cell

    def restore_cell(self):
        """一覧を作り直した後も、同じ項目を選んだままにする。要素を選び直したときは、その要素に移る。"""
        s = self.s
        shown = s, s.animation, s.selected
        key, prop = self.cell
        if shown != self.shown or self.cell not in self.model.rows or s.doc.particle and not prop:
            key, prop = s.selected, prop if prop in fields(s.doc) else "position"
        self.shown, self.cell = shown, (key, prop)
        self.focus_cell()

    def focus_cell(self):
        if self.cell in self.model.rows:
            self.grid.setCurrentIndex(self.model.index(self.model.rows.index(self.cell), int(self.s.frame)))

    def count_keys(self):
        count = len(self.selected())
        self.remove_keys.setText(f"キーを削除（{count} 個）" if count > 1 else "キーを削除")
        self.remove_keys.setEnabled(bool(count) and not self.playing)

    def show_events(self, anim, frame):
        """アニメーションイベントの一覧を出し、今の時刻のものを選んで示す。"""
        found, counts = [], {}
        for event in sorted(anim.get("events", []), key=lambda e: e["frame"]):
            order = counts.get(event["frame"], 0)       # 同じ時刻の中での順番
            counts[event["frame"]] = order+1
            found.append((event["frame"], order, event["name"], event["value"]))
        if found != self.listed:                # 押した行を、その処理の途中で消さない
            self.listed = found
            self.events.clear()
            for at, order, name, value_ in found:
                item = QListWidgetItem(f"{at} f　{name}"+(f"　{value_}" if value_ else ""))
                item.setData(Qt.ItemDataRole.UserRole, (at, order))
                item.setToolTip(event_tip(dict(name=name, value=value_)))
                self.events.addItem(item)
        now = self.events.currentRow()
        if not (0 <= now < len(found) and found[now][0] == frame):
            self.events.setCurrentRow(next((i for i, row in enumerate(found) if row[0] == frame), -1))
        self.caption.setText(f"アニメーションイベント　{len(found)} 件"+("" if found else "\n「イベント」で、今のフレームに加えます"))

    def edit_event(self, item):
        frame, self.picked = item.data(Qt.ItemDataRole.UserRole)
        try:
            if int(self.s.frame) == frame:
                self.run("event_edit")
        finally:
            self.picked = None

    def inspect(self):
        """選んだマスのキーか、その時刻の値を欄に出す。"""
        s = self.s
        key, prop = self.model.active = self.location()
        self.grid.viewport().update()
        f = int(s.frame+.5)
        anim = s.doc.animations[s.animation]
        keys = (track(anim, key) or {}).get(prop, [])
        k = next((k for k in keys if k["frame"] == f), None)
        target = s, s.animation, key, prop, f
        keep = self.draft and target == self.target and not k
        self.target, self.draft = target, keep
        known = key in s.doc.nodes
        editable = known and not s.playing and not s.doc.readonly and key not in s.doc.locks.get("elements", ())
        self.editor.setEnabled(editable)
        self.add_key.setEnabled(editable and not k)
        self.count_keys()
        listing = not key and not prop
        for widget in (self.editor, self.add_key, self.remove_keys):
            widget.setVisible(not listing)
        self.events.setVisible(listing)
        if listing:
            self.editor.timer.stop()
            self.editor.show_field(None)
            self.show_events(anim, f)
            return
        if not key or not (k or known):
            self.editor.timer.stop()
            self.editor.show_field(None)
            self.caption.setText(key or "要素を選択")
            return
        prev = next((k for k in reversed(keys) if k["frame"] < f), None)
        self.caption.setText(f"{key}  {LABEL[prop]}  {prev['frame'] if prev else 0} → {f}"
                             + ("" if k else "\nキーなし"))
        if not keep:
            self.editor.load(prop, value(prop, k) if k else base(evaluate(s.doc, s.animation, f).nodes[key], prop),
                             (k or prev or {}).get("ease", "Step" if prop == "size" else "Linear"),
                             (k or {}).get("direction", 0), s.doc)

    def write(self):
        """欄の値を、選んだキーに反映する。キーがなければ、「キーを追加」で使うまで欄に残す。"""
        s = self.s
        if not self.target or self.target[0] is not s or not self.target[2]:
            return
        _, name, key, prop, f = self.target
        if name != s.animation or prop != self.editor.prop or s.playing:
            return
        old = next((k for k in (track(s.doc.animations.get(name, dict(tracks=[])), key) or {}).get(prop, [])
                    if k["frame"] == f), None)
        if not old:
            self.draft = True
            return
        k = self.draft_key(prop, f)
        if any(old.get(field, default) != k[field] for field, default in
               ((n, dict(ease="Step" if prop == "size" else "Linear", direction=0).get(n)) for n in k)):
            self.window.operate(dict(type="SetKey", animation=name, elementId=key, property=prop, key=k))
        else:
            self.inspect()

    def draft_key(self, prop, frame):
        """欄に入力した値のキー。"""
        current = self.editor.value()
        if self.window.inspector.integer_snap.isChecked():
            current = snap_transform(prop, current)
        k = as_key(prop, frame, current)
        if prop in CONTINUOUS:
            k["ease"] = self.editor.ease.currentText()
        if prop == "rotation":
            k["direction"] = self.editor.direction.currentData()
        return k

    def menu(self, point):
        index = self.grid.indexAt(point)
        if not index.isValid():
            return
        if index not in self.grid.selectedIndexes():
            self.grid.setCurrentIndex(index)
        self.pick(index)
        menu = QMenu(self)
        actions = ([("現在値で追加・編集", "edit"), ("コピー", "copy"), ("切り取り", "cut"),
                    ("貼り付け", "paste"), ("左右反転コピー", "mirror"), ("Ease 変更", "ease"),
                    ("削除", "remove")] if index.row() else
                   [("追加", "event"), ("編集・移動・削除", "event_edit"), ("同時刻の並べ替え", "reorder")])
        for label, code in actions+[("フレーム挿入", "insert"), ("フレーム削除", "frames")]:
            menu.addAction(label).triggered.connect(lambda _, k=code: self.run(k))
        menu.exec(self.grid.viewport().mapToGlobal(point))

    def run(self, action, *args):
        try:
            self.perform(action, *args)
        except InterruptedError:
            pass
        except (Problem, ValueError, ArithmeticError) as exc:
            self.window.statusBar().fail(exc)

    def ask_names(self, *values, extra=()):
        """アニメーションの ID、名前、説明を入力する。"""
        doc = self.s.doc
        same = same_id(doc.animations, "アニメーション")

        def refusal(key):
            try:
                safe(self.window.storage.root, f"{doc.target}/Animations/{key}.json")
            except Problem:
                return "この ID は Windows が予約しているため使えません"
            return same(key)

        dialog = NameDialog(self, "アニメーション", refusal, *values, extra=extra)
        if not dialog.exec():
            raise InterruptedError
        return dialog.values()

    def perform(self, action, *args):
        s = self.s
        if not s or not self.window.ready():
            return
        name = s.animation
        if action == "log":
            self.log.show()
            return
        if action == "onion":
            settings = input_text("過去枚数,未来枚数,間隔,不透明度%", self, "1,1,1,25")
            past, future, step, alpha = map(int, settings.split(","))
            if min(past, future, alpha) < 0 or step <= 0 or alpha > 100:
                raise ValueError("残像設定を確認してください")
            self.window.preview.ghosts = past, future, step, alpha/100
            self.onion.setChecked(True)
            self.window.preview.request()
            return
        if action == "create":
            if s.doc.particle and not s.selected:
                raise ValueError("先にパーツを追加してください")
            frames = QLineEdit(placeholderText="空欄で自動。60 f = 1 秒")
            frames.setValidator(QIntValidator(0, 2147483647, frames))
            new, text, memo = self.ask_names(extra=[("再生尺（f）", frames)])
            op = dict(type="CreateAnimation", animation=new, name=text, memo=memo)
            if frames.text():
                op.update(durationFrames=int(frames.text()))
            if self.window.operate(op):
                s.show_animation(new)
                self.window.refresh()
            return
        if not name:
            self.window.statusBar().fail("アニメーションを選択してください")
            return
        anim = s.doc.animations[name]
        end = duration(anim)
        if action == "play":
            if not end:
                return
            if not s.playing:
                if s.frame >= end:
                    s.frame = 0
                s.play_image = s.image
                if not s.frame:
                    for event in anim.get("events", []):
                        if event["frame"] == 0:
                            self.notify(event)
                self.last = time.monotonic()
                self.timer.start()
            s.playing = not s.playing
            self.window.preview.request()
            self.display()
            self.window.update_details()
            return
        if action in ("prev", "next"):
            self.seek(int(s.frame)+(1 if action == "next" else -1))
            return
        s.begin_edit()
        self.display()
        key, prop = self.location()
        f = int(s.frame)
        commands = []

        def add(kind, **kw):
            commands.append(dict(type=kind, animation=name, **kw))

        def accept(text):
            if QMessageBox.question(self, "確認", text) != QMessageBox.StandardButton.Yes:
                raise InterruptedError

        if action in ("duplicate", "rename"):
            renaming = action == "rename"
            new, text, memo = self.ask_names(name if renaming else "", anim.get("name", "") if renaming else "",
                                             anim.get("memo", ""), name if renaming else None)
            if new != name:
                add("RenameAnimation" if renaming else "DuplicateAnimation", newName=new)
            elif (text, memo) == (anim.get("name", ""), anim.get("memo", "")):
                return
            commands.append(dict(type="SetAnimationDescription", animation=new, name=text, memo=memo))
            if self.window.operate(commands):
                s.animation = new
                self.window.refresh()
            return
        if action == "delete":
            using = users(s.doc, name)
            if using:
                accept(f"「{title(name, anim)}」を削除しますか？\n次のステートで使っています。削除すると、何も再生しなくなります。\n"+"、".join(using))
                self.window.operate(dict(type="DeleteAnimation", animation=name), confirm=True)
                return
            add("DeleteAnimation")
        elif action == "duration":
            text = input_text("再生尺（空欄で自動）", self, str(anim.get("durationFrames", "")))
            add("SetDuration", durationFrames=int(text) if text else None)
        elif action == "retarget":
            src = ask("変更元", self, [r["elementId"] for r in anim["tracks"]])
            add("SetTrackTarget", elementId=src, targetElementId=ask("変更先", self, list(s.doc.nodes)))
        elif action in ("insert", "frames"):
            count = int(input_text("フレーム数", self, "1"))
            scope = ask("対象", self, ["選択要素", "全要素"])
            all_rows = scope == "全要素"
            affected = set(k for (k, _), _ in self.selected()) or {s.selected}
            if not all_rows and not affected <= s.doc.nodes.keys():
                raise ValueError("対象を選択してください")
            accept(f"{scope}  {f}～{f+count-1}  {count} f  アニメーションイベントは{'対象' if all_rows else '固定'}")
            add("InsertFrames" if action == "insert" else "DeleteFrames", frame=f, count=count,
                scope="All" if all_rows else "Elements", **({} if all_rows else {"elementIds": sorted(affected)}))
        elif action == "mirror":
            dst = ask("反転先", self, list(s.doc.nodes))
            mode = ask("時間移動", self, ["指定", "周回", "半周期"])
            opts = dict(halfCycle=True) if mode == "半周期" else dict(offsetFrames=int(input_text("時間差", self, "0")))
            generate = mode != "指定" and ask("終端キー", self, ["生成しない", "生成する"]) == "生成する"
            add("MirrorKeys", sourceElementId=key, targetElementId=dst, mirrorX=True,
                wrap=mode != "指定", generateEndKey=generate, **opts)
        elif action in ("event", "event_edit", "reorder"):
            items = [e for e in anim.get("events", []) if e["frame"] == f]
            e = dict(name="", value="")
            if action != "event":
                if not items:
                    raise ValueError("この時刻にイベントはありません")
                idx = self.picked if self.picked is not None else int(ask("イベント", self, [f"{i}  {v['name']}" for i, v in enumerate(items)]).split()[0])
                e = items[idx]
                ref = dict(frame=f, index=idx, expectedName=e["name"])
            if action == "reorder":
                add("ReorderEvent", **ref, toIndex=int(input_text("順番（0 始まり）", self, str(idx))))
            else:
                label = input_text("イベント名（空欄で削除）", self, e["name"])
                if not label:
                    if action != "event":
                        add("RemoveEvent", **ref)
                else:
                    data = dict(name=label, value=input_text("値", self, e["value"]))
                    if action == "event":
                        add("AddEvent", event=dict(frame=f, **data))
                    else:
                        # 使う側の名前は自動で変えず、使っている場所を示して尋ねる
                        last = all(v is e or v["name"] != e["name"] for v in anim["events"])
                        places, linked = rename_marker(s.doc, name, e["name"], label) if label != e["name"] and last else ([], [])
                        if places:
                            answer = choose(self, "イベントの名前", f"「{e['name']}」を使っている場所も、「{label}」に変えますか？",
                                            "、".join(places)+"\n変えなければ、これらの場所では、イベントが見つからなくなります。", "使う場所も変える", "イベントだけ変える")
                            if answer is None:
                                raise InterruptedError
                            linked = [] if answer else linked
                        add("UpdateEvent", **ref, values=data)
                        commands += linked
                        to = int(input_text("フレーム", self, str(f)))
                        if to != f:
                            add("MoveEvent", frame=f, index=idx, toFrame=to)
        elif action in ("write", "edit", "add"):
            if action == "add":
                key = s.selected
                props = self.choose_fields()
            else:
                props = [prop]
            if key not in s.doc.nodes:
                raise ValueError("要素を選択してください")
            for p in props:
                if action == "write":
                    add("SetKey", elementId=key, property=p, key=self.draft_key(p, f))
                    continue
                k = as_key(p, f, base(s.pose().nodes[key], p))
                keys = (track(anim, key) or {}).get(p, [])
                prev = next((v for v in reversed(keys) if v["frame"] <= f), {})
                if p in CONTINUOUS:
                    k["ease"] = self.editor.ease.currentText() if action != "add" else prev.get("ease", "Step" if p == "size" else "Linear")
                if p == "rotation" and action != "add":
                    k["direction"] = self.editor.direction.currentData()
                if prev.get("frame") == f and action == "add":
                    accept(f"{key} {LABEL[p]} を上書きしますか？")
                add("SetKey", elementId=key, property=p, key=k)
        else:
            records = self.selected()
            if action == "drag":
                records, offset, copying = args
            if action in ("copy", "cut"):
                self.buffer = deepcopy(records)
            if action == "ease":
                curve = ask("Ease", self, EASES)
                for (node, p), k in records:
                    if p in CONTINUOUS:
                        add("SetEase", elementId=node, property=p, frame=k["frame"], ease=curve)
            if action in ("cut", "remove") or action == "drag" and not copying:
                for (node, p), k in records:
                    add("RemoveKey", elementId=node, property=p, frame=k["frame"])
            if action in ("paste", "drag"):
                if action == "paste":
                    records = self.buffer
                    offset = f-min((k["frame"] for _, k in records), default=f)
                single = len({n for (n, _), _ in records}) == 1
                for (node, p), k in records:
                    dst = key if single and action == "paste" else node
                    at = k["frame"]+offset
                    if any(v["frame"] == at for v in (track(anim, dst) or {}).get(p, [])) and not any(
                            c.get("frame") == at and c.get("elementId") == dst and c.get("property") == p for c in commands):
                        accept(f"{dst} {LABEL[p]} {at} を上書きしますか？")
                    add("SetKey", elementId=dst, property=p, key=dict(k, frame=at))
        if commands:
            self.window.operate(commands)

    def choose_fields(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("現在値でキーを追加")
        layout = QVBoxLayout(dialog)
        boxes = {p: QCheckBox(LABEL[p]) for p in fields(self.s.doc)}
        for p, box in boxes.items():
            box.setChecked(p == self.location()[1])
            layout.addWidget(box)
        for label, checked in (("全選択", True), ("全解除", False)):
            self.button_all(layout, boxes, label, checked)
        buttons = decision_buttons()
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        describe(dialog, KEYS | {LABEL[p]: f"今の「{LABEL[p]}」の値で、キーを追加します" for p in boxes})
        return [p for p, b in boxes.items() if b.isChecked()] if dialog.exec() else []

    @staticmethod
    def button_all(layout, boxes, label, checked):
        button = QPushButton(label)
        button.clicked.connect(lambda: [b.setChecked(checked) for b in boxes.values()])
        layout.addWidget(button)
