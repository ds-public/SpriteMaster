"""画像一覧、描画設定、選択と色制限の操作。"""

import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QLabel,
    QMessageBox, QScrollBar, QGridLayout, QWidget,
)

from ..application.history import Budget
from ..core.colors import canonical, valid
from ..core.model import Problem
from ..core.palettes import clashes, colors, titles, usable
from ..core.structure import edit
from . import dialogs
from .asking import InputDialog
from .image_size import ask_size
from .tool_icons import tool_icon
from .importing import ALIGNS, FILTERS, import_files
from .panels import choices, color_icon, low_list, Swatches
from .palette import PaletteDialog, button, DITHER
from .personal import settings
from .tips import identity, rows


MODES = {"None": "制限なし", "Warning": "警告", "Nearest": "近似色"}


def scrollbars(canvas, layout, *, default_grid=0):
    preview = not hasattr(canvas, "area")
    if preview:
        wrapper = QWidget()
        viewport_layout = QGridLayout(wrapper)
        viewport_layout.setContentsMargins(0, 0, 0, 0)
        viewport_layout.setSpacing(0)
        viewport_layout.setColumnMinimumWidth(1, 14)
        viewport_layout.setRowMinimumHeight(1, 14)
        viewport_layout.setColumnStretch(0, 1)
        viewport_layout.setRowStretch(0, 1)
        layout.replaceWidget(canvas, wrapper)
        layout.setStretchFactor(wrapper, 1)
        viewport_layout.addWidget(canvas, 0, 0)
    bars = []
    for axis, orientation in zip("xy", (Qt.Orientation.Horizontal, Qt.Orientation.Vertical)):
        bar = QScrollBar(orientation, wrapper if preview else canvas)
        if preview:
            row, col = (1, 0) if axis == "x" else (0, 1)
            viewport_layout.addWidget(bar, row, col)
        bars.append(bar)

        def move(value, key=axis):
            setattr(canvas, "offset_"+key, value)
            canvas.update()
        bar.valueChanged.connect(move)

    def adjust(*_):
        w, h = canvas.width(), canvas.height()
        if preview:
            sizes = [size*canvas.zoom for size in canvas.canvas_size()]
        else:
            if not canvas.session or canvas.session.pixels is None:
                sizes = (0, 0)
            else:
                sizes = (canvas.area().width(), canvas.area().height())
        for i, (bar, size, extent) in enumerate(zip(bars, sizes, (w, h))):
            extra = max(0, math.ceil(size-extent))
            start = round(min(0, size-extent)/2) if preview else -(extra//2)
            bar.setRange(start, start+extra)
            bar.setPageStep(extent)
            if not preview:
                bar.setGeometry((0 if not i else w-14), (h-14 if not i else 0),
                                (w-14 if not i else 14), (14 if not i else h-14))
            bar.setVisible(extra > 0)
    canvas.bars = bars
    canvas.adjust_bars = adjust
    canvas.zoomed.connect(adjust)
    row = QHBoxLayout()
    layout.addLayout(row)
    row.addLayout(canvas.footer, 1)          # 対象の情報と倍率。グリッドは右端に寄せる
    row.addWidget(QLabel("グリッド"))
    canvas.grid_picker = grid = QComboBox()
    grid.addItems(["なし", "8", "16", "32", "64"])
    grid.setFixedWidth(56)
    row.addWidget(grid)
    intervals = (0, 8, 16, 32, 64)

    def change(index):
        canvas.grid = intervals[index]
        canvas.update()
    grid.currentIndexChanged.connect(change)
    grid.setCurrentIndex(intervals.index(default_grid))


def ask(title, parent, values):
    text, ok = InputDialog.getItem(parent, title, title, values, 0, False)
    if not ok:
        raise InterruptedError
    return text


def choose(title, parent, names):
    """names（保存する値と表示名の対応）を表示名で選ばせ、保存する値を返す。"""
    text = ask(title, parent, list(names.values()))
    return next(code for code, name in names.items() if name == text)


def input_text(title, parent, initial=""):
    text, ok = InputDialog.getText(parent, title, title, text=initial)
    if not ok:
        raise InterruptedError
    return text


class PalettePicker(QComboBox):
    """使うパレットの一覧。設定欄をスクロールしただけで切り替わらないようにする。"""

    def __init__(self, choose):
        super().__init__()
        self.setSizeAdjustPolicy(self.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.activated.connect(lambda index: choose(self.itemData(index)))
        rows(self.view())

    def wheelEvent(self, event):
        event.ignore()

    def populate(self, palettes, binding):
        self.clear()
        self.addItem("パレット未指定", None)
        used = binding["name"]
        known = titles(palettes)
        for name, shown in (known if used is None or used in known else known | {used: used}).items():
            palette = palettes.get(name)
            text = f"{shown}   {len(usable(palette))}/{palette['maxColors']}" if palette else f"{shown}   見つかりません"
            if name == used:
                text += "   " + MODES[binding["mode"]]
            self.addItem(text, name)
            self.setItemData(self.count()-1, identity(name, palette), Qt.ItemDataRole.ToolTipRole)
        self.setCurrentIndex(self.findData(used) if used else 0)


class Tools:
    def draw_tool_icons(self):
        for i, action in enumerate(self.tool_actions):
            icon = tool_icon(self.tools.itemData(i))
            self.tools.setItemIcon(i, icon)
            self.tools.buttons.button(i).setIcon(icon)
            action.setIcon(icon)

    def setup_tools(self, left, panel, right, preview):
        self.personal = settings()
        self.budget = Budget(self.personal.value("history/count", 100, int),
                             self.personal.value("history/mib", 512, int) << 20)
        self.palette_window = None
        self.images = QComboBox()
        self.image_list = low_list()
        self.image_list.itemClicked.connect(lambda item: self.image_selected(self.image_list.row(item)))
        left.addWidget(self.image_list, 1)
        self.pin = QCheckBox("編集画像を固定")
        self.pin.clicked.connect(self.pin_image)
        left.addWidget(self.pin)
        menu = self.menuBar().addMenu("画像")
        for key, title in [("CreateImage", "新規 PNG"), ("ImportImage", "取り込み"),
                           ("DuplicateImage", "複製"), ("RenameImage", "改名"),
                           ("DeleteImage", "未使用画像を削除"), ("ClearImage", "全消去"),
                           ("ResizeImage", "画像リサイズ"), ("ResizeCanvas", "キャンバスリサイズ"),
                           ("ReplaceColor", "色置換"), ("Reference", "参照画像")]:
            menu.addAction(title+"…").triggered.connect(lambda _, k=key: self.image_action(k))
        image_actions = QHBoxLayout()
        self.new_image = button("新規 PNG", lambda: self.image_action("CreateImage"))
        image_actions.addWidget(self.new_image)
        self.assign_button = button("要素へ割当", self.assign)
        image_actions.addWidget(self.assign_button)
        left.addLayout(image_actions)
        line = QHBoxLayout()
        line.setSpacing(4)
        panel.insertLayout(1, line)
        self.tools = QComboBox()
        self.tool_actions = []
        for i, (title, key, tool) in enumerate(zip(
                ["ペン", "消しゴム", "スポイト", "塗りつぶし", "直線", "矩形", "楕円", "矩形選択", "グラデーション"],
                "BEIGLUOMD", ["Stroke", "Erase", "Pick", "Fill", "Line", "Rectangle", "Ellipse", "Select", "Gradient"])):
            self.tools.addItem(f"{title}   {key}", tool)
            self.tools.setItemIcon(i, tool_icon(tool))
            action = menu.addAction(title)
            self.tool_actions.append(action)
            action.setShortcut(QKeySequence(key))
            action.triggered.connect(lambda _, n=i: self.tools.setCurrentIndex(n))

        choices(line, self.tools)
        self.draw_tool_icons()

        def choose(i):
            if self.ready():
                self.canvas.selection = None
                self.canvas.tool = self.tools.itemData(i)
                self.canvas.update()
                configure(i)
            else:
                self.tools.blockSignals(True)
                self.tools.setCurrentIndex(self.tools.findData(self.canvas.tool))
                self.tools.buttons.button(self.tools.currentIndex()).setChecked(True)
                self.tools.blockSignals(False)
        self.brush = size = QComboBox()
        size.addItems(["1 px", "3 px", "5 px", "7 px"])
        size.currentIndexChanged.connect(lambda i: setattr(self.canvas, "size_px", 1+i*2))
        flags = QHBoxLayout()
        panel.insertLayout(2, flags)
        flags.addWidget(size)
        options = []
        for title, prop in [("塗り", "filled"), ("ブレンド", "blend"), ("左右ミラー", "mx"), ("上下ミラー", "my")]:
            option = QCheckBox(title)
            option.toggled.connect(lambda on, attr=prop: setattr(self.canvas, attr, on))
            flags.addWidget(option)
            options.append(option)
        gradient = QWidget()
        row = QHBoxLayout(gradient)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(button("始点色", self.choose_color))

        def set_end():
            self.canvas.end_color = self.canvas.pen
            end.setIcon(color_icon(self.canvas.pen))
        end = button("描画色を終点に", set_end)
        end.setIcon(color_icon(self.canvas.end_color))
        row.addWidget(end)
        self.gradient_axis = axis = QComboBox()
        axis.addItems(["自動", "横", "縦"])
        axis.currentIndexChanged.connect(lambda i: setattr(self.canvas, "axis", (None, "X", "Y")[i]))
        row.addWidget(axis)
        panel.insertWidget(3, gradient)
        selection = QWidget()
        row = QHBoxLayout(selection)
        row.setContentsMargins(0, 0, 0, 0)
        for title, code in zip(("コピー", "貼付", "左右", "上下", "左90°", "右90°"), ("Copy", "Paste", "X", "Y", 90, -90)):
            row.addWidget(button(title, lambda _, k=code: self.route_edit(k)))
        panel.insertWidget(4, selection)

        def configure(i):
            gradient.setVisible(i == 8)
            selection.setVisible(i == 7)
            size.setVisible(i in (0, 1, 4, 5, 6))
            options[0].setVisible(i in (5, 6))
            options[1].setVisible(i not in (1, 2))
            for opt in options[2:]:
                opt.setVisible(i in (0, 1, 4, 5, 6))
        configure(0)
        self.tools.currentIndexChanged.connect(choose)
        for label, target in [("等倍", 1), ("全体に合わせる", "image"), ("選択範囲に合わせる", "selection")]:
            menu.addAction(label).triggered.connect(lambda _, value=target: self.canvas.zoom_to(value))
        for label, key, code in [("選択解除", "Ctrl+D", "Deselect"), ("全選択", "Ctrl+A", "All"), ("コピー", "Ctrl+C", "Copy"),
                                 ("切り取り", "Ctrl+X", "Cut"), ("貼り付け", "Ctrl+V", "Paste"),
                                 ("選択範囲を消去", "Delete", "Clear"), ("左右反転", "", "X"),
                                 ("上下反転", "", "Y"), ("左90度回転", "", 90), ("右90度回転", "", -90)]:
            action = menu.addAction(label)
            if key:
                action.setShortcut(QKeySequence(key))
            action.triggered.connect(lambda _, k=code: self.route_edit(k))
        menu = self.menuBar().addMenu("パレット")
        menu.addAction("共通パレット編集…").triggered.connect(self.show_palettes)
        for key, title in [("SetPaletteBinding", "関連付け"), ("RemovePaletteBinding", "解除"),
                           ("QuantizeImage", "減色")]:
            menu.addAction(title).triggered.connect(lambda _, k=key: self.image_action(k))
        self.layout_menu.addAction("履歴上限…").triggered.connect(self.limits)
        scrollbars(self.canvas, panel)
        scrollbars(self.preview, preview, default_grid=8)
        self.canvas.picked.connect(self.pick)
        self.binding = PalettePicker(self.choose_palette)
        self.used = QComboBox()
        self.used.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.used.activated.connect(lambda i: self.pick(self.used.itemData(i)) if i else None)
        self.colors_grid = Swatches(self.pick)
        right.addWidget(self.binding)
        right.addWidget(self.colors_grid)
        right.addWidget(self.used)
        right.addWidget(button("共通パレット編集", self.show_palettes))

    def route_edit(self, code):
        if self.states.active:
            self.states.command(code)
            return
        grid = self.timeline.grid
        if grid.hasFocus() and self.session and self.session.animation:
            if code == "All":
                grid.selectAll()
            elif code == "Deselect":
                grid.clearSelection()
            elif code in ("Clear", "Copy", "Cut", "Paste"):
                self.timeline.run("remove" if code == "Clear" else code.lower())
            return
        self.canvas.command(code)

    def limits(self):
        count, ok = InputDialog.getInt(self, "履歴", "タブ別の件数", self.budget.limit, 1, 10000)
        if ok:
            mib, ok = InputDialog.getInt(self, "履歴", "全タブ合計 MiB", self.budget.capacity >> 20, 1, 65536)
            if ok:
                self.budget.limit, self.budget.capacity = count, mib << 20
                self.personal.setValue("history/count", count)
                self.personal.setValue("history/mib", mib)
                self.budget.trim()
                self.refresh()

    def ready(self):
        self.timeline.editor.flush()
        self.states.flush()
        if not self.session:
            return True
        if (not valid(self.color.text()) or
                self.session.selected and (not valid(self.inspector.color.text())
                or any(not spin.hasAcceptableInput() for spin in self.inspector.fields.values()))):
            self.statusBar().fail("入力値を修正するか Esc で取り消してください")
            return False
        return self.canvas.finish()

    def show_palettes(self):
        try:
            if self.palette_window is None:
                self.palette_window = PaletteDialog(self)
            self.palette_window.show()
            self.palette_window.raise_()
        except (Problem, OSError) as exc:
            self.statusBar().fail(exc)

    def flush_palette(self):
        """共通パレットの色とキーの値のうち、変えている途中のものを確定する。"""
        self.timeline.editor.flush()
        if self.palette_window:
            self.palette_window.flush()

    def pick(self, color):
        self.color.setText(color)
        self.set_color()

    def choose_palette(self, name):
        """一覧で選んだパレットを、開いているデータに関連付ける。制限の方式は今の設定を引き継ぐ。"""
        s = self.session
        now = s.doc.binding
        if name == now["name"]:
            return
        if name is None:
            op = dict(type="RemovePaletteBinding")
        else:
            mode = now["mode"] if now["name"] else s.doc.project.get("defaults", {}).get("paletteMode", "None")
            op = dict(type="SetPaletteBinding", palette=name, mode=mode, dithering=now["dithering"])
        if not self.operate(op):
            self.refresh_tools()            # 変えられなかったときは、元の表示に戻す

    def pin_image(self, checked):
        s = self.session
        if s and self.ready():
            s.pinned = checked
            s.override = s.image if checked else None
            self.update_details()

    def image_selected(self, index):
        if self.ready():
            self.session.override = self.images.itemData(index)
            self.update_details()

    def assign(self):
        s = self.session
        if not s or not s.selected or not s.image:
            self.statusBar().fail("画像と要素を選択してください")
            return
        image = s.image
        e = s.doc.nodes[s.selected]
        ops = [dict(type="SetElementImage", elementId=s.selected, image=image)]
        if not e["image"] and not any(e["size"].values()):
            h, w = s.doc.images[image].shape[:2]
            ops.append(dict(type="SetElement", elementId=s.selected, values=dict(size=dict(width=w, height=h))))
        self.operate(ops)

    def refresh_tools(self):
        s = self.session
        self.pin.setEnabled(bool(s and s.image))
        self.pin.setChecked(bool(s and s.pinned))
        self.images.clear()
        self.image_list.clear()
        self.colors_grid.populate([], 4)
        self.binding.clear()
        self.used.clear()
        # 開いているデータがなければ、描画色とパレットを選んでも、画像や動きを加えようとしても、対象がない
        for widget in (self.swatch, self.color, self.binding, self.colors_grid,
                       self.pin, self.new_image, self.assign_button, self.create_animation):
            widget.setVisible(s is not None)
        self.used.setVisible(bool(s and s.pixels is not None))      # 画像がなければ選べる色もない
        if not s:
            return
        for name in sorted(s.doc.images):
            self.images.addItem(name, name)
            h, w = s.doc.images[name].shape[:2]
            self.image_list.addItem(f"{name}.png   {w}×{h}")
        self.images.setCurrentIndex(self.images.findData(s.image))
        self.image_list.setCurrentRow(self.images.currentIndex())
        name, bad = s.doc.binding["name"], {}
        self.binding.populate(s.doc.palettes, s.doc.binding)
        if s.pixels is not None:
            if getattr(self, "_last_pixels", None) is not s.pixels:
                self._last_pixels = s.pixels
                self._colors = colors([s.pixels])
            self.used.addItem(f"使用色  {len(self._colors)}")
            for e in self._colors[:256]:
                self.used.addItem(f"{e['color']}  × {e['count']}", e["color"])
        if name in s.doc.palettes:
            pal = s.doc.palettes[name]
            entries = [(item["name"], item["color"]) for item in pal["colors"]]
            capacity, bad = pal["maxColors"], clashes(pal["colors"])
        else:
            entries = [(str(e["count"])+" px", e["color"]) for e in self._colors[:256]] if s.pixels is not None else []
            capacity = next(n for n in (4, 16, 64, 256) if len(entries) <= n)
        self.colors_grid.populate(entries, capacity, bad)

    def image_action(self, kind):
        s = self.session
        if not s or not self.ready():
            return
        try:
            if kind == "ImportImage":
                paths = dialogs.open_files(self, "PNG 取り込み（複数選択可）", "PNG (*.png)")
                if paths:
                    import_files(self, paths)
                return
            op = dict(type=kind, image=s.image)
            if kind == "Reference":
                path = dialogs.open_file(self, "参照画像（取消で解除）", "PNG (*.png)")
                self.canvas.reference = QImage(path) if path else None
                self.canvas.update()
                return
            if kind == "CreateImage":
                op["image"] = input_text("画像名", self)
            if kind in ("DuplicateImage", "RenameImage"):
                op["newName"] = input_text("新しい画像名", self)
            if kind in ("CreateImage", "ResizeImage", "ResizeCanvas"):
                defaults = s.doc.project.get("defaults", {})
                h, w = (s.pixels.shape[:2] if kind != "CreateImage" and s.pixels is not None
                        else (defaults.get("imageHeight", 8), defaults.get("imageWidth", 8)))
                title = {"CreateImage": "新規 PNG の大きさ", "ResizeImage": "画像の大きさ", "ResizeCanvas": "キャンバスの大きさ"}[kind]
                size = ask_size(self, title, (w, h), s.doc.project, ratio=kind == "ResizeImage")
                if not size:
                    return
                op.update(width=size[0], height=size[1])
            if kind == "ResizeCanvas":
                op["align"] = choose("基準位置", self, {code: name for name, code in ALIGNS})
            if kind == "ResizeImage":
                op["filter"] = choose("補間方式", self, {code: name for name, code in FILTERS})
            if kind in ("SetPaletteBinding", "QuantizeImage"):
                names = titles(self.project.current)
                if not names:
                    self.show_palettes()
                    return
                op["palette"] = choose("パレット", self, names)
                if kind == "SetPaletteBinding":
                    op["mode"] = choose("パレット外の色", self, MODES)
            if kind in ("SetPaletteBinding", "QuantizeImage"):
                op["dithering"] = choose("ディザリング", self, DITHER)
            if kind == "ReplaceColor":
                op["from"] = input_text("元の色", self, self.canvas.pen)
                op["to"] = input_text("置換色", self, self.canvas.end_color)
                scope = ask("置換対象", self, (["選択範囲"] if self.canvas.selection else [])+["現在の画像", "全画像"])
                if scope == "選択範囲":
                    op["rect"] = self.canvas.selection
                op["allImages"] = scope == "全画像"
            if kind in ("ReplaceColor", "QuantizeImage"):
                after = edit(s.doc, op, None, [])[0]
                summary = []
                for k, pixels in after.images.items():
                    count = int((pixels != s.doc.images[k]).any(axis=2).sum())
                    if count:
                        refs = [e["id"] for e in s.doc.elements if e["image"] == k]
                        summary.append(f"{k}   {count} px   "+", ".join(refs))
                if not summary:
                    self.statusBar().showMessage("変更画素はありません")
                    return
                if kind == "QuantizeImage":
                    count = len(usable(s.doc.palettes[op["palette"]]))
                    summary.insert(0, f"{titles(s.doc.palettes)[op['palette']]}  {count} 色（透明色を含む）  ディザリング {DITHER[op['dithering']]}")
                else:
                    summary.insert(0, f"{canonical(op['from'])} → {canonical(op['to'])}")
                if QMessageBox.question(self, "変更画素と共有先", "\n".join(summary)) != QMessageBox.StandardButton.Yes:
                    return
            if kind in ("SetPaletteBinding", "RemovePaletteBinding"):
                op.pop("image")
            if self.operate(op) and kind in ("RenameImage", "DuplicateImage", "CreateImage"):
                s.override = op.get("newName", op["image"])
                self.update_details()
        except InterruptedError:
            return
        except (Problem, OSError, ValueError) as exc:
            self.statusBar().fail(exc)
