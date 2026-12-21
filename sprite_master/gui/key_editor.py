"""選んだマスの、キーの値を入力する欄。項目に合う部品だけを表示する。"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QWidget,
)

from ..core.colors import NOTATION, canonical, valid
from ..core.motion import CONTINUOUS
from ..core.palettes import clashes
from .color_picker import SETTLE, ColorPicker
from .inspector import CompactNumber, StillChoice
from .panels import ColorButton

EASES = ["Linear", "Step"] + [prefix+group for group in
         "Sine Quad Cubic Quart Quint Expo Circ Back Elastic Bounce".split()
         for prefix in ("In", "Out", "InOut")]
DIRECTIONS = [("自動", 0), ("左回り", 1), ("右回り", -1)]
# 項目ごとの（値の名前, 見出し, 説明）、小数の桁数、最小値。桁数と範囲は保存形式に合わせる
NUMBERS = dict(
    position=([("x", "X", "横の位置"), ("y", "Y", "縦の位置。上が正です")], 4, -1e10),
    size=([("width", "X", "幅"), ("height", "Y", "高さ")], 4, 0),
    rotation=([(None, "角度", "度の単位です。左回りが正、右回りが負です")], 4, -1e10),
    scale=([(None, "倍率", "0 以上の倍率です。1 で元の大きさになります")], 6, 0),
    priority=([(None, "優先度", "整数です。大きいほど手前に表示します。負の値も使えます")], 0, -1e10),
)
CHECKS = dict(visible=("表示する", "オンで表示します。オフにすると、子の要素も隠れます"),
              flipX=("左右反転", "オンで左右反転します。子の要素も反転します"),
              flipY=("上下反転", "オンで上下反転します。子の要素も反転します"))


class KeyEditor(QWidget):
    """値が変わると changed を送る。読み込みによる変化では送らない。"""

    changed = Signal()
    error = Signal(str)

    def __init__(self):
        super().__init__()
        self.prop, self.color, self.palette = None, "#FFFFFFFF", None
        self.loading = self.typing = False
        self.form = QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.numbers, self.checks, self.rows = {}, {}, {}
        for prop, (axes, decimals, low) in NUMBERS.items():
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(2)
            for axis, title, tip in axes:
                if axis:
                    row.addWidget(QLabel(title))
                spin = CompactNumber()
                spin.setProperty("ratio", prop == "scale")
                if prop == "rotation":
                    spin.setSuffix("°")
                spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
                spin.setDecimals(decimals)
                spin.setRange(low, 1e10)
                spin.setMinimumSize(44, 24)
                spin.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                spin.setToolTip(tip)
                spin.valueChanged.connect(self.typed)
                spin.editingFinished.connect(self.finish)
                self.numbers[prop, axis] = spin
                row.addWidget(spin, 1)
            self.add(prop, "" if axes[0][0] else axes[0][1], line)
        self.swatch = ColorButton("乗算色を選ぶ画面を開きます")
        self.swatch.setFixedSize(40, 26)
        self.swatch.clicked.connect(self.choose_color)
        self.hex = QLineEdit()
        self.hex.setToolTip("乗算色です。#AARRGGBB か #RRGGBB で入力します")
        self.hex.editingFinished.connect(self.from_hex)
        line = QWidget()
        row = QHBoxLayout(line)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.swatch)
        row.addWidget(self.hex, 1)
        self.add("color", "", line)
        self.image = StillChoice()
        self.image.setToolTip("表示する画像を選びます")
        self.image.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.image.activated.connect(self.edited)
        self.add("image", "画像", self.image)
        for prop, (title, tip) in CHECKS.items():
            self.checks[prop] = check = QCheckBox(title)
            check.setToolTip(tip)
            check.clicked.connect(self.edited)
            self.add(prop, "", check)
        self.direction = StillChoice()
        for title, code in DIRECTIONS:
            self.direction.addItem(title, code)
        self.direction.activated.connect(self.edited)
        self.form.addRow("方向", self.direction)
        self.ease = StillChoice()
        self.ease.addItems(EASES)
        self.ease.activated.connect(self.edited)
        self.form.addRow("Ease", self.ease)
        self.timer = QTimer(self, singleShot=True, interval=SETTLE)
        self.timer.timeout.connect(self.settle)
        self.show_field(None)

    def add(self, prop, title, widget):
        self.rows[prop] = widget
        self.form.addRow(*([title] if title else []), widget)

    def show_field(self, prop):
        self.prop = prop
        for name, widget in self.rows.items():
            self.form.setRowVisible(widget, name == prop)
        self.form.setRowVisible(self.direction, prop == "rotation")
        self.form.setRowVisible(self.ease, prop in CONTINUOUS)

    def load(self, prop, value, ease, direction, doc):
        """値を表示する。入力の途中で反映したときは、打っている数値欄を書き換えない。"""
        self.show_field(prop)
        self.loading = True
        try:
            for (name, axis), spin in self.numbers.items():
                if name == prop and not (self.typing and spin.hasFocus()):
                    spin.setValue(value[axis] if axis else value)
            if prop == "color":
                self.show_color(value)
                self.palette = doc.palettes.get(doc.binding["name"])
            elif prop == "image":
                self.image.clear()
                if not doc.particle or value is None:
                    self.image.addItem("画像なし", None)
                for name in sorted(doc.images):
                    self.image.addItem(name, name)
                self.image.setCurrentIndex(self.image.findData(value))
            elif prop in self.checks:
                self.checks[prop].setChecked(value)
            self.ease.setCurrentText(ease)
            self.direction.setCurrentIndex(self.direction.findData(direction))
        finally:
            self.loading = False

    def show_color(self, color):
        self.color = color
        self.hex.setText(color)
        self.swatch.set_color(color)

    def value(self):
        if self.prop in NUMBERS:
            values = {axis: self.numbers[self.prop, axis].value() for axis, _, _ in NUMBERS[self.prop][0]}
            if None not in values:
                return values
            return int(values[None]) if self.prop == "priority" else values[None]
        if self.prop == "color":
            return self.color
        return self.image.currentData() if self.prop == "image" else self.checks[self.prop].isChecked()

    def typed(self):
        if not self.loading:
            self.timer.start()

    def settle(self):
        """打ち終えるのを待ってから反映する。"""
        self.typing = True
        try:
            self.edited()
        finally:
            self.typing = False

    def finish(self):
        if not self.loading:
            self.edited()

    def flush(self):
        """反映を待っている値があれば、すぐに反映する。"""
        if self.timer.isActive():
            self.edited()

    def edited(self):
        self.timer.stop()
        self.changed.emit()

    def from_hex(self):
        if not valid(self.hex.text()):
            self.hex.setText(self.color)
            self.error.emit("乗算"+NOTATION)
        else:
            self.set_color(canonical(self.hex.text()))

    def set_color(self, color):
        self.show_color(color)
        self.edited()

    def choose_color(self):
        self.picker().exec()

    def picker(self):
        entries, capacity, bad = [], 16, {}
        if self.palette:
            entries = [(e["name"], e["color"]) for e in self.palette["colors"]]
            capacity, bad = self.palette["maxColors"], clashes(self.palette["colors"])
        return ColorPicker(self.window(), "乗算色", self.color, self.set_color, entries, capacity, bad)

    def setEnabled(self, enabled):
        for widget in (*self.rows.values(), self.ease, self.direction):
            widget.setEnabled(enabled)
