"""共通パレットの独立した編集画面。"""

from pathlib import Path
import re

from PySide6.QtCore import QEvent, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from ..core.colors import NOTATION, canonical, hex_color, rgba, valid
from ..core.model import NAME_LENGTH, Problem
from ..core.palettes import CLEAR, clashes, colors, extracted, titles, usable
from . import dialogs
from .color_picker import SETTLE, Channels, Sample
from .panels import cross, paint_color
from .tips import PALETTE, PALETTE_INFO, describe

# 升目の色の操作。前の 3 つは右クリックのメニューにも出す
SLOT_KEYS = {"copy": ("コピー", "Ctrl+C"), "paste": ("貼り付け", "Ctrl+V"), "cut": ("切り取り", "Ctrl+X"),
             "duplicate": ("空きへ複製", "Ctrl+D"), "erase": ("色を消す", "Del")}
SWAP = "ドラッグ＆ドロップで、色の位置を入れ替えられます"
DITHER = {"None": "なし", "Bayer2x2": "ベイヤー 2×2", "Bayer4x4": "ベイヤー 4×4", "Bayer8x8": "ベイヤー 8×8",
          "FloydSteinberg": "誤差拡散（Floyd–Steinberg）"}


def button(title, callback):
    widget = QPushButton(title)
    widget.setAutoDefault(False)
    widget.clicked.connect(callback)
    return widget


class ColorGrid(QWidget):
    """登録色の升目。クリックで選び、ドラッグで 2 つの色の位置を入れ替える。"""

    def __init__(self, choose, swap, remove, menu):
        super().__init__()
        self.choose, self.swap, self.remove, self.menu = choose, swap, remove, menu
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.entries, self.bad = [], {}
        self.selected = self.press = self.target = None
        self.side, self.cell = 4, 36

    def populate(self, entries, selected):
        self.entries, self.selected = entries, selected
        self.bad = clashes(entries)
        self.side = int(len(entries)**.5) or 4
        self.cell = {2: 72, 4: 54, 8: 36, 16: 28}[self.side]
        self.setFixedSize(QSize(self.side, self.side)*self.cell)
        self.update()

    def recolor(self, index, color):
        """確定前の色を見せる。使えない色の印も、その色で付け直す。"""
        self.entries = [e | dict(color=color) if i == index else e for i, e in enumerate(self.entries)]
        self.bad = clashes(self.entries)
        self.update()

    def box(self, i):
        return QRect(i % self.side*self.cell, i//self.side*self.cell, self.cell-2, self.cell-2)

    def at(self, position):
        x, y = (int(v)//self.cell for v in (position.x(), position.y()))
        i = y*self.side+x
        return i if 0 <= x < self.side and 0 <= y < self.side and i < len(self.entries) else None

    def hovered(self):
        """マウスポインターの下にある色の番号。"""
        return self.at(self.mapFromGlobal(QCursor.pos()))

    def contextMenuEvent(self, event):
        i = self.selected if event.reason() == event.Reason.Keyboard else self.at(event.pos())
        if i is not None and i < len(self.entries) and not self.press:
            where = self.mapToGlobal(self.box(i).center()) if event.reason() == event.Reason.Keyboard else event.globalPos()
            self.menu(i, where)

    def paintEvent(self, event):
        painter = QPainter(self)
        for i, e in enumerate(self.entries):
            area = self.box(i)
            paint_color(painter, area, e["color"])
            if i in self.bad:
                cross(painter, area)
        for i, color in ((self.selected, "#48D9BE"), (self.target, "#FFCE65")):
            if i is not None and i < len(self.entries):
                for width, shade in ((5, "#101722"), (2, color)):
                    painter.setPen(QPen(QColor(shade), width))
                    painter.drawRect(self.box(i).adjusted(1, 1, -2, -2))
        painter.end()

    def explain(self, i):
        e = self.entries[i]
        text = f"{i} 番  "+"  ".join(part for part in (e["name"], e["color"]) if part)
        if i == 0:
            return text+"\n完全透明に固定した色です"
        return text+(f"\n使えません: {self.bad[i]}" if i in self.bad else "")

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            i = self.at(event.pos())
            self.setToolTip("" if i is None else self.explain(i))
        return super().event(event)

    def mousePressEvent(self, event):
        i = self.at(event.position())
        if event.button() == Qt.MouseButton.LeftButton and i is not None:
            self.press = i, event.position()
            self.choose(i)

    def mouseMoveEvent(self, event):
        # 0 番は固定なので、つかむことも置くこともできない
        if not self.press or not self.press[0] or (
                self.target is None and (event.position()-self.press[1]).manhattanLength() < QApplication.startDragDistance()):
            return
        i = self.at(event.position())
        self.target = i or self.press[0]
        self.setCursor(Qt.CursorShape.ClosedHandCursor if i else Qt.CursorShape.ForbiddenCursor)
        self.update()

    def mouseReleaseEvent(self, event):
        source, target = self.press and self.press[0], self.target
        self.cancel()
        if target and source != target:
            self.swap(source, target)

    def cancel(self):
        self.press = self.target = None
        self.unsetCursor()
        self.update()

    def keyPressEvent(self, event):
        steps = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -self.side, Qt.Key.Key_Down: self.side}
        if event.key() == Qt.Key.Key_Escape and self.press:
            self.cancel()
        elif event.key() == Qt.Key.Key_Delete:
            self.remove()
        elif event.key() in steps and self.entries:
            i = (self.selected or 0)+steps[event.key()]
            if 0 <= i < len(self.entries):
                self.choose(i)
        else:
            super().keyPressEvent(event)


class InfoDialog(QDialog):
    """パレットの ID と、画面に示す名前を決める。ID が使えるものになるまで決定できない。"""

    def __init__(self, parent, shared, key="", name="", renaming=False):
        super().__init__(parent)
        self.setWindowTitle("パレット情報")
        self.resize(520, 0)
        self.shared, self.original = shared, key if renaming else None
        layout = QFormLayout(self)
        self.key = QLineEdit(key, maxLength=NAME_LENGTH, placeholderText="半角英数字とアンダースコア（_）")
        self.name = QLineEdit(name, maxLength=NAME_LENGTH, placeholderText="日本語も使えます")
        self.reason = QLabel(objectName="refusal", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.note = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        for label in (self.reason, self.note):       # 理由の有無で、入力中に画面の高さが変わらないようにする
            label.ensurePolished()
            label.setMinimumHeight(label.fontMetrics().lineSpacing()*2+10)
            label.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addRow("パレットID", self.key)
        layout.addRow("", self.reason)
        layout.addRow("パレット名", self.name)
        layout.addRow("", self.note)
        buttons = QDialogButtonBox()
        self.ok = buttons.addButton("決定", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("キャンセル", QDialogButtonBox.ButtonRole.RejectRole)
        layout.addRow(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.key.textChanged.connect(self.check)
        self.name.textChanged.connect(self.check)
        self.check()
        describe(self, PALETTE_INFO)

    def problem(self):
        key = self.key.text()
        if key == self.original:
            return ""           # 以前に付けた、ハイフンを含む ID はそのまま使える
        if not key:
            return "パレットIDを入力してください"
        if not re.fullmatch("[A-Za-z0-9_]+", key):
            return "使えない文字があります。半角英数字とアンダースコア（_）だけで入力してください。空白も使えません"
        return self.shared.refusal(key)

    def check(self):
        text, bad = self.problem(), any(ord(c) < 32 for c in self.name.text())
        self.reason.setText(text)
        self.note.setObjectName("refusal" if bad else "")
        self.note.style().unpolish(self.note)
        self.note.style().polish(self.note)
        self.note.setText("使えない文字（タブなど）があります" if bad else "省略できます。空のときは、パレットIDを表示に使います")
        self.ok.setEnabled(not text and not bad)

    def values(self):
        return self.key.text(), self.name.text().strip()


class PaletteDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.shared = owner.project
        self.shared.load()
        self.selected, self.index, self.pending = "", None, None
        self.copied = None              # コピーか切り取りをした色。OS のクリップボードとは分ける
        self.closed = {}                # 開いていない制作データの使用色。画面に戻るたびに調べ直す
        self.setObjectName("palettes")
        layout = QHBoxLayout(self)
        left, middle, right = QVBoxLayout(), QVBoxLayout(), QVBoxLayout()
        for col in (left, middle, right):
            layout.addLayout(col, int(col is right))       # 広げた分は、値を調整する右側に使う
        self.names = QListWidget()
        self.names.setFixedWidth(170)
        self.names.currentItemChanged.connect(lambda item: self.show_set(item.data(Qt.ItemDataRole.UserRole) if item else ""))
        left.addWidget(self.names)
        for title, code in [("新規", "CreatePalette"), ("複製", "DuplicatePalette"),
                            ("改名", "RenamePalette"), ("削除", "DeletePalette"),
                            ("読み込み", "ImportPalette"), ("書き出し", "ExportPalette"),
                            ("使用色を抽出", "ExtractPalette")]:
            left.addWidget(button(title, lambda _, k=code: self.change(k)))
        self.save = button("プロジェクトの保存", owner.save_project)
        left.addWidget(self.save)
        self.limit = QComboBox()
        self.limit.addItems(["4", "16", "64", "256"])
        self.limit.setCurrentText("16")
        self.limit.activated.connect(lambda: self.change("SetPaletteLimit"))
        middle.addWidget(QLabel("上限色数"))
        middle.addWidget(self.limit)
        self.grid = ColorGrid(self.select, self.swap, lambda: self.slot("erase"), self.show_menu)
        middle.addWidget(self.grid)
        middle.addStretch()
        self.report = QLabel()
        self.report.setWordWrap(True)
        middle.addWidget(self.report)
        self.number = QLabel()
        right.addWidget(self.number)
        self.sample = Sample()
        right.addWidget(self.sample)
        self.name = QLineEdit(placeholderText="名前なし")
        self.name.setToolTip("選んだ色の名前です。空のままでも使えます")
        self.name.textEdited.connect(lambda: self.explain())
        self.name.editingFinished.connect(self.rename)
        self.hex = QLineEdit()
        self.hex.setToolTip("選んだ色の値です。#AARRGGBB か #RRGGBB で入力します")
        self.hex.editingFinished.connect(self.from_hex)
        right.addWidget(QLabel("色名  /  #AARRGGBB"))
        right.addWidget(self.name)
        right.addWidget(self.hex)
        self.channels = Channels(right, self.from_values, self.flush)
        self.values = self.channels.rows
        self.problem = QLabel(objectName="problem")
        self.problem.setWordWrap(True)
        self.problem.setMinimumHeight(self.problem.fontMetrics().lineSpacing()*2)
        right.addWidget(self.problem)
        self.remove = button("色を削除", lambda: self.change("RemovePaletteColor"))
        self.undo = button("元に戻す", lambda: self.change("undo"))
        self.redo = button("やり直し", lambda: self.change("redo"))
        right.addWidget(self.remove)
        line = QHBoxLayout()
        right.addLayout(line)
        line.addWidget(self.undo)
        line.addWidget(self.redo)
        right.addStretch()
        # 値を動かしている間の変化を、1 回の操作として記録する
        self.timer = QTimer(self, singleShot=True, interval=SETTLE)
        self.timer.timeout.connect(self.settle)
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=lambda: self.change("undo"))
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=lambda: self.change("redo"))
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save_now)
        for kind, (_, keys) in SLOT_KEYS.items():
            QShortcut(QKeySequence(keys), self, activated=lambda k=kind: self.slot(k))
        for kind in (QLineEdit, QSpinBox):
            for widget in self.findChildren(kind):
                widget.installEventFilter(self)
        self.reload("")
        self.mark()
        self.report.setText("\n".join(owner.storage.palette_notes()))
        describe(self, PALETTE, combos=[*self.channels.tips, (self.limit, "パレットの色の数を選びます。使っている色が外れる数には減らせません")])

    def save_now(self):
        self.flush()
        self.save.click()

    def eventFilter(self, target, event):
        """文字の入力欄にフォーカスがあっても、マウスが色の上にあれば、色の操作を優先する。"""
        if (event.type() == QEvent.Type.ShortcutOverride and self.grid.hovered() is not None and
                QKeySequence(event.keyCombination()) in [QKeySequence(keys) for _, keys in SLOT_KEYS.values()]):
            event.ignore()
            return True
        return super().eventFilter(target, event)

    def event(self, event):
        if event.type() == QEvent.Type.WindowActivate:
            self.closed.clear()
        return super().event(event)

    def hideEvent(self, event):
        self.flush()
        super().hideEvent(event)

    def mark(self):
        """未保存の変更と、元に戻す・やり直しの可否を示す。"""
        self.setWindowTitle("共通パレット" + (" *" if self.shared.dirty else ""))
        self.save.setEnabled(self.shared.dirty)
        self.undo.setEnabled(bool(self.shared.undo))
        self.redo.setEnabled(bool(self.shared.redo))

    @property
    def entry(self):
        """選択中の色。0 番も含む。"""
        palette = self.shared.current.get(self.selected)
        return palette["colors"][self.index] if palette and self.index is not None else None

    def from_values(self, color, index):
        if index != 3 and self.hex.text() == CLEAR:
            color.setAlpha(255)         # 未使用の枠では、色を動かした時点で見えるようにする
        self.fill(color, index >= 4)
        self.edit(hex_color(color.getRgb()))

    def from_hex(self):
        if not self.index:
            return
        try:
            color = canonical(self.hex.text())
        except Problem:
            self.tell(NOTATION)
            return
        self.fill(QColor(*rgba(color).tolist()))
        self.edit(color)
        self.flush()

    def fill(self, color, keep_hsv=False):
        self.hex.setText(hex_color(color.getRgb()))
        self.channels.fill(color, keep_hsv)

    def edit(self, color):
        """変えた色をすぐに見せ、値が落ち着いてから確定する。"""
        if self.index:
            self.pending = color
            self.grid.recolor(self.index, color)
            self.explain()
            self.timer.start()

    def settle(self):
        if self.channels.held() or self.name.hasFocus() and self.name.isModified():
            self.timer.start()
        else:
            self.flush()

    def flush(self):
        """確定前の色を、パレットに反映する。"""
        self.timer.stop()
        color, self.pending = self.pending, None
        old = self.entry
        if color is None or not old or color == old["color"]:
            return
        follow = self.owner.canvas.pen == old["color"]
        if self.perform([dict(type="SetPaletteColor", palette=self.selected, colorIndex=self.index, color=color)]):
            # 描画色に使っている色を変えたときは、描画色も合わせる
            if follow and self.index not in self.grid.bad:
                self.owner.pick(color)

    def explain(self):
        """選択中の色の見本と、使えない理由を示す。"""
        entries, index = self.grid.entries, self.index
        reason = self.grid.bad.get(index)
        self.number.setText("選択中の色" if index is None else f"選択中の色  {index} 番")
        self.sample.show_color(entries[index]["color"] if entries and index is not None else CLEAR, bool(reason))
        text, hint = self.name.text().strip(), False
        if index == 0:
            hint = True
            text = "0 番は #00000000（完全透明）に固定しています"
        elif index is None:
            hint = True
            text = "「新規」でパレットを作ると、色を編集できます" if not entries else ""
        elif text and self.taken(text):
            text = self.taken(text)
        else:
            hint = not reason
            text = f"使えない色です: {reason}" if reason else SWAP
        self.tell(text, hint)

    def tell(self, text, hint=False):
        """色の下に、直すべき点か案内（hint）を示す。案内は警告と文字色を変える。"""
        self.problem.setText(text)
        self.problem.setProperty("hint", hint)
        self.problem.style().unpolish(self.problem)
        self.problem.style().polish(self.problem)

    def taken(self, text):
        """名前 text を付けられない理由。"""
        if valid(text) and canonical(text) != (self.pending or self.entry["color"]):
            return "#AARRGGBB の形の名前は付けられません"
        if any(e["name"] == text for i, e in enumerate(self.shared.current[self.selected]["colors"]) if i != self.index):
            return "同じ名前の色があります。別の名前にしてください"

    def rename(self):
        text = self.name.text().strip()
        self.flush()
        if not self.index or text == self.entry["name"]:
            return
        if text and self.taken(text):
            self.name.setText(text)
            self.explain()
            return
        self.perform([dict(type="RenamePaletteColor", palette=self.selected, colorIndex=self.index, newName=text)])

    def reload(self, name):
        self.names.blockSignals(True)
        self.names.clear()
        keys = list(titles(self.shared.current))
        for key, text in titles(self.shared.current).items():
            item = QListWidgetItem(text, self.names)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(f"パレットID: {key}")
        self.names.setCurrentRow(keys.index(name) if name in keys else 0)
        self.names.blockSignals(False)
        self.show_set(name if name in keys else keys[0] if keys else "")

    def show_set(self, name):
        if name != self.selected:
            self.flush()
            self.index = None
        self.timer.stop()
        self.pending = None
        self.selected = name
        palette = self.shared.current.get(name)
        if palette:
            self.limit.setCurrentText(str(palette["maxColors"]))
            if self.index is None or self.index >= palette["maxColors"]:
                self.index = 1
        else:
            self.index = None
        self.grid.populate(palette["colors"] if palette else [], self.index)
        self.show_entry()

    def show_entry(self):
        entry, free = self.entry, bool(self.index)
        self.grid.selected = self.index
        self.grid.update()
        self.name.setText(entry["name"] if entry else "")
        self.fill(QColor(*rgba(entry["color"] if entry else CLEAR).tolist()))
        for widget in (self.name, self.hex, *(w for pair in self.values for w in pair)):
            widget.setEnabled(free)
        self.remove.setEnabled(free and entry != dict(name="", color=CLEAR))
        self.explain()

    def select(self, index):
        self.rename()
        self.flush()
        self.index = index
        self.show_entry()
        if index not in self.grid.bad:
            self.owner.pick(self.entry["color"])

    def swap(self, source, target):
        self.rename()
        self.flush()
        self.index = target
        if not self.perform([dict(type="ReorderPaletteColor", palette=self.selected, colorIndex=source, index=target)]):
            self.index = source
            self.show_entry()

    def filled(self, index):
        """0 番と、色のない枠（#00000000）を除く。同じ色で × が付いた枠は、色があるものとして扱う。"""
        return bool(index) and index < len(self.grid.entries) and self.grid.entries[index]["color"] != CLEAR

    def build_menu(self, index):
        menu = QMenu(self)
        for kind in ("copy", "paste", "cut"):
            label, keys = SLOT_KEYS[kind]
            action = menu.addAction(f"{label}\t{keys}")
            # 貼り付けは、色のない枠にもできる。0 番は固定なので、どれもできない
            action.setEnabled(bool(index) and self.copied is not None if kind == "paste" else self.filled(index))
            action.triggered.connect(lambda _, k=kind: self.slot(k, index))
        return menu

    def show_menu(self, index, where):
        menu = self.build_menu(index)
        menu.exec(where)
        menu.deleteLater()

    def slot(self, kind, index=None):
        """升目の色を操作する。対象は index か、なければマウスの下の色。削除だけは、選択中の色でもよい。"""
        if self.grid.press:
            return
        if index is None:
            index = self.grid.hovered()
        if index is None and kind == "erase":
            index = self.index
        if not index:
            return              # 0 番は固定。マウスが色の上にないときも何もしない
        self.rename()
        self.flush()
        if kind == "paste":
            if self.copied is None:
                self.report.setText("貼り付ける色がありません。先に色をコピーしてください")
            else:
                self.put(index, self.copied)
            return
        if not self.filled(index):
            return
        color = self.grid.entries[index]["color"]
        if kind in ("copy", "cut"):
            self.copied = color
            self.report.setText(f"{color} をコピーしました")
        if kind in ("cut", "erase"):
            self.perform([dict(type="RemovePaletteColor", palette=self.selected, colorIndex=index)])
        elif kind == "duplicate":
            # 後ろの空きから探し、なければ先頭へ戻る。同じ色で × が付いた枠の色は消さない
            count = len(self.grid.entries)
            free = next((i for i in [*range(index+1, count), *range(1, index)] if not self.filled(i)), None)
            if free is None:
                self.report.setText("複製先の空きがありません")
            else:
                self.put(free, color)

    def put(self, index, color):
        """枠の色を変え、続けて値を直せるように選ぶ。色名は変えない。"""
        self.index = index
        if not self.perform([dict(type="SetPaletteColor", palette=self.selected, colorIndex=index, color=color)]):
            self.show_entry()

    def agree(self, paths):
        title = "次の対象を保存して改名しますか？" if paths else "パレットを削除しますか？"
        return QMessageBox.question(self, "確認", title+"\n"+"\n".join(paths),
                                    defaultButton=QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def change(self, kind):
        self.rename()
        self.flush()
        try:
            ops = None if kind in ("undo", "redo") else self.build(kind)
        except (Problem, OSError, ValueError) as exc:
            self.report.setText(str(exc))
            return
        if ops or kind in ("undo", "redo"):
            self.perform(ops, kind)

    def perform(self, ops, kind=""):
        """共通パレットを変え、画面に反映する。変わったときだけ True を返す。"""
        done = False
        try:
            if not self.owner.ready():
                self.reload(self.selected)      # 反映できない色を、画面に残さない
                self.report.setText("編集画面に確定できない入力があります。直してから変えてください")
                return False
            if ops is None:
                self.shared.history(kind == "redo", self.agree)
                name, done = self.selected, True
            else:
                done = self.shared.execute(ops, self.agree)
                name = ops[0].get("newName", ops[0]["palette"]) if done and "colorIndex" not in ops[0] else self.selected
            self.reload(name)
            if done:
                self.owner.refresh()
                self.report.setText("改名を保存しました\n"*bool(ops and ops[0]["type"] == "RenamePalette")+self.diagnose())
        except (Problem, OSError, ValueError) as exc:
            self.reload(self.selected)
            self.report.setText(str(exc))
        self.mark()
        return done

    def used_colors(self):
        """制作データごとの、パレット名と画像別の使用色。制作データではないフォルダと読めないものは除く。"""
        tabs = {tab.doc.target: tab.doc for tab in self.owner.sessions}
        for item in self.owner.storage.list():
            path = item["path"]
            if path not in tabs and path in self.closed:
                yield path, *self.closed[path]
                continue
            try:
                doc = tabs.get(path) or self.owner.storage.read(path)
            except (Problem, OSError):
                continue
            name = doc.binding["name"]
            found = {k: {e["color"] for e in colors([data])} for k, data in doc.images.items()} if name else {}
            if path not in tabs:
                self.closed[path] = name, found
            yield path, name, found

    def diagnose(self):
        reports = []
        for path, name, images in self.used_colors():
            palette = self.shared.current.get(name)
            if palette:
                allowed = {e["color"] for e in usable(palette)}
                bad = [k for k, found in images.items() if found-allowed]
                if bad:
                    reports.append(f"{path} {len(bad)} 件  "+", ".join(bad))
        return "パレット外の色\n"+"\n".join(reports) if reports else ""

    def build(self, kind):
        name = self.selected
        limit = int(self.limit.currentText())
        if kind in ("CreatePalette", "ImportPalette", "ExtractPalette", "RenamePalette", "DuplicatePalette"):
            old, entries, path, title = self.shared.current.get(name), [], None, ""
            if kind in ("RenamePalette", "DuplicatePalette"):
                if not old:
                    raise Problem("PALETTE_NOT_FOUND", "パレットを選択してください")
                if kind == "RenamePalette":
                    title = old.get("name", "")
            if kind == "ImportPalette":
                path = dialogs.open_file(self, "読み込み", "Palette (*.json)")
                if not path:
                    return
                title = self.owner.storage.import_palette(path).get("name", "")
            if kind == "ExtractPalette":
                tab = self.owner.session
                if not tab or tab.pixels is None:
                    raise Problem("IMAGE_NOT_FOUND", "抽出元を選択してください")
                entries, omitted = extracted(tab.pixels, limit)
                if omitted:
                    QMessageBox.information(self, "抽出", f"{omitted} 色を省略します")
            renaming = kind == "RenamePalette"
            dialog = InfoDialog(self, self.shared, name if renaming else Path(path).stem if path else "", title, renaming)
            if not dialog.exec():
                return
            key, text = dialog.values()
            if renaming and key == name:
                return [dict(type="SetPaletteName", palette=name, name=text)] if text != title else None
            if renaming or kind == "DuplicatePalette":
                return [dict(type=kind, palette=name, newName=key, name=text)]
            if path:
                return [dict(type=kind, palette=key, source=path, name=text)]
            return [dict(type="CreatePalette", palette=key, name=text, maxColors=limit, colors=entries)]
        if not name:
            raise Problem("PALETTE_NOT_FOUND", "パレットを選択してください")
        op = dict(type=kind, palette=name)
        if kind == "ExportPalette":
            path = dialogs.save_file(self, "書き出し", "Palette (*.json)", name+".json")
            if path:
                with open(path, "xb") as file:
                    file.write(self.owner.storage.serialize(self.shared.current[name], "Palette"))
            return
        if kind == "DeletePalette":
            return [op]
        if kind == "SetPaletteLimit":
            return [dict(op, maxColors=limit)]
        if kind == "RemovePaletteColor" and not self.remove.isEnabled():
            return
        return [dict(op, colorIndex=self.index)]
