"""画像の幅と高さの入力画面。使えない寸法では決定できないようにする。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout,
)

from .tips import describe

UNIT = 8
LIMITS = 2048, 2048             # プロジェクトに上限の設定がないとき


def scaled(length, other, base):
    """length に合わせて縦横比を保つ、もう一方の長さ。8 の倍数に丸める。"""
    return max(UNIT, UNIT*((2*length*other+UNIT*base)//(2*UNIT*base)))


class Side(QSpinBox):
    """8 の倍数だけを受け付ける数値の欄。"""

    def __init__(self, value, high):
        super().__init__()
        self.setRange(UNIT, max(value, high//UNIT*UNIT))
        self.setSingleStep(UNIT)
        self.setValue(value)
        self.setMinimumWidth(90)

    def validate(self, text, pos):
        found = super().validate(text, pos)
        if found[0] == QValidator.State.Acceptable and int(text) % UNIT:
            return QValidator.State.Intermediate, text, pos
        return found

    def fixup(self, text):
        # 欄を離れたときは、最も近い使える値に直す
        value = int(text) if text.isdecimal() else self.value()
        return str(min(self.maximum(), max(UNIT, (value+UNIT//2)//UNIT*UNIT)))

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.hasAcceptableInput():
            self.interpretText()            # 直した値を見せてから、次の Enter で決定させる
            self.editingFinished.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class SizeDialog(QDialog):
    def __init__(self, parent, title, size, limits, ratio=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.size_ = size
        self.sides = [Side(value, high) for value, high in zip(size, limits)]
        layout = QVBoxLayout(self)
        top = [side.maximum() for side in self.sides]
        span = f"範囲 {UNIT}～{top[0]}" if top[0] == top[1] else f"範囲 X {UNIT}～{top[0]}、Y {UNIT}～{top[1]}"
        layout.addWidget(QLabel(f"{UNIT} の倍数のみ可　{span}"))
        row = QHBoxLayout()
        layout.addLayout(row)
        for label, side in zip("XY", self.sides):
            row.addWidget(QLabel(label))
            row.addWidget(side, 1)
            side.lineEdit().textChanged.connect(self.check)
            side.editingFinished.connect(self.check)        # 値を直している途中の判定をやり直す
        self.ratio = QCheckBox("縦横比を保つ", checked=ratio)
        self.ratio.setVisible(ratio)
        layout.addWidget(self.ratio)
        for i, side in enumerate(self.sides):
            side.valueChanged.connect(lambda value, index=i: self.follow(index, value))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.done_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        describe(self, {"縦横比を保つ": "一方を変えると、もう一方も同じ割合で変えます",
                        "OK": ("この大きさに決めます", "X と Y を 8 の倍数にしてください")})
        self.sides[0].selectAll()

    def check(self):
        self.done_button.setEnabled(all(side.hasAcceptableInput() for side in self.sides))

    def follow(self, index, value):
        if not self.ratio.isChecked():
            return
        other = self.sides[1-index]
        other.blockSignals(True)
        other.setValue(scaled(value, self.size_[1-index], self.size_[index]))
        other.blockSignals(False)
        self.check()

    def values(self):
        return tuple(side.value() for side in self.sides)


def ask_size(parent, title, size, project, ratio=False):
    """幅と高さを尋ねる。取りやめは None。"""
    limits = project.get("limits", {})
    limits = limits.get("maxImageWidth", LIMITS[0]), limits.get("maxImageHeight", LIMITS[1])
    dialog = SizeDialog(parent, title, size, limits, ratio)
    return dialog.values() if dialog.exec() else None
