"""ARGB と HSV で色を決める部品。共通パレットの画面と、色を選ぶ画面で使う。"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSlider, QSpinBox, QVBoxLayout, QWidget

from ..core.colors import NOTATION, canonical, hex_color, rgba, valid
from ..core.palettes import CLEAR
from . import theme
from .panels import Swatches, cross, paint_color
from .tips import CHANNEL, describe

SETTLE = 400        # 値を動かしている間の変化を、1 回の操作にまとめる時間（ミリ秒）


class Sample(QWidget):
    """編集中の色の見本。"""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(220, 72)
        self.show_color(CLEAR, False)

    def show_color(self, color, bad=False):
        self.color, self.bad = color, bad
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        area = self.rect().adjusted(1, 1, -1, -1)
        paint_color(painter, area, self.color)
        if self.bad:
            cross(painter, area)
        painter.setPen(theme.color("swatch_edge"))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.end()


class Channels:
    """R・G・B・A と H・S・V の、つまみと数値欄。どれを変えても、残りを合わせる。"""

    def __init__(self, layout, changed, released):
        self.changed = changed          # changed(色, 動かした成分の番号)
        self.rows = []
        self.tips = []                  # 成分の文字と、マウスを重ねたときの説明
        for i, label in enumerate("RGBAHSV"):
            if label == "H":
                layout.addSpacing(12)
            line = QHBoxLayout()
            layout.addLayout(line)
            title = QLabel(label)
            title.setObjectName("channel"+label)
            self.tips.append((title, CHANNEL[label]))
            line.addWidget(title)
            slider, spin = QSlider(Qt.Orientation.Horizontal), QSpinBox()
            slider.setMinimumWidth(180)     # 隣の欄に押されても、動かせる幅を残す
            for widget in (slider, spin):
                widget.setRange(0, 359 if label == "H" else 255)
                line.addWidget(widget)
            slider.valueChanged.connect(spin.setValue)
            spin.valueChanged.connect(slider.setValue)
            spin.valueChanged.connect(lambda _, index=i: self.edited(index))
            slider.sliderReleased.connect(released)
            self.rows.append((spin, slider))

    def edited(self, index):
        r, g, b, a, h, s, v = [spin.value() for spin, _ in self.rows]
        self.changed(QColor(r, g, b, a) if index < 4 else QColor.fromHsv(h, s, v, a), index)

    def fill(self, color, keep_hsv=False):
        for i, n in enumerate(color.getRgb()+color.getHsv()[:3]):
            if i < 4 or not keep_hsv:
                for widget in self.rows[i]:
                    widget.blockSignals(True)
                    widget.setValue(max(0, n))
                    widget.blockSignals(False)

    def held(self):
        return any(slider.isSliderDown() for _, slider in self.rows)


class ColorPicker(QDialog):
    """色を 1 つ決める画面。変えた色は、開いたまま apply(色) ですぐに反映する。"""

    def __init__(self, parent, title, color, apply, entries=(), capacity=16, bad=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.apply, self.color, self.applied = apply, color, color
        layout = QVBoxLayout(self)
        self.sample = Sample()
        layout.addWidget(self.sample)
        layout.addWidget(QLabel("#AARRGGBB"))
        self.hex = QLineEdit()
        self.hex.setToolTip("色の値です。#AARRGGBB か #RRGGBB で入力します")
        self.hex.editingFinished.connect(self.from_hex)
        layout.addWidget(self.hex)
        self.channels = Channels(layout, self.edited, self.flush)
        self.problem = QLabel(objectName="warning")
        layout.addWidget(self.problem)
        self.swatches = None
        if entries:
            layout.addWidget(QLabel("パレットの色"))
            self.swatches = Swatches(self.pick)
            self.swatches.populate(entries, capacity, bad)
            layout.addWidget(self.swatches)
        close = QPushButton("閉じる")
        close.setAutoDefault(False)
        close.clicked.connect(self.accept)
        layout.addWidget(close)
        self.timer = QTimer(self, singleShot=True, interval=SETTLE)
        self.timer.timeout.connect(self.settle)
        self.show_color(QColor(*rgba(color).tolist()))
        describe(self, combos=self.channels.tips)

    def show_color(self, color, keep_hsv=False):
        self.color = hex_color(color.getRgb())
        self.hex.setText(self.color)
        self.sample.show_color(self.color)
        self.problem.clear()
        self.channels.fill(color, keep_hsv)

    def edited(self, color, index):
        self.show_color(color, index >= 4)
        self.timer.start()

    def from_hex(self):
        if not valid(self.hex.text()):
            self.problem.setText(NOTATION)
            return
        self.pick(canonical(self.hex.text()))

    def pick(self, color):
        self.show_color(QColor(*rgba(color).tolist()))
        self.flush()

    def settle(self):
        if self.channels.held():
            self.timer.start()
        else:
            self.flush()

    def flush(self):
        self.timer.stop()
        if self.color != self.applied:
            self.applied = self.color
            self.apply(self.color)

    def done(self, result):
        self.flush()
        super().done(result)
