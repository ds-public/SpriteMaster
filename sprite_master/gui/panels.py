"""編集領域の共通部品。"""

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QPushButton, QVBoxLayout, QWidget, QToolTip, QSizePolicy, QListWidget,
    QStyledItemDelegate,
)

from . import theme

NAME_LENGTH = 6


def short_name(name):
    """狭い欄でも寸法と倍率が見えるよう、長い画像名を省略する。"""
    return name[:NAME_LENGTH]+"…" if len(name) > NAME_LENGTH else name+".png"


class LowRow(QStyledItemDelegate):
    """文字の高さに合わせた低い行。Windows の標準の行は高く、一覧に少ししか並ばない。"""

    def sizeHint(self, option, index):
        return QSize(super().sizeHint(option, index).width(), option.fontMetrics.height()+8)


def low_list(kind=QListWidget):
    rows = kind()
    rows.setStyleSheet("QListWidget { font-size:12px; } QListWidget::item { padding:0 3px; }")
    rows.setItemDelegate(LowRow(rows))
    return rows


def checker():
    tile = QPixmap(24, 24)
    tile.fill(QColor("#FFFFFF"))
    painter = QPainter(tile)
    for n in (0, 12):
        painter.fillRect(n, n, 12, 12, QColor("#BFCDE0"))
    painter.end()
    return tile


def paint_color(painter, rect, color):
    """ピクセル編集と同じ市松模様に、色を不透明度ごと重ねる。"""
    painter.drawTiledPixmap(rect, checker())
    painter.fillRect(rect, QColor(color))


def color_icon(color):
    image = QPixmap(24, 24)
    painter = QPainter(image)
    paint_color(painter, image.rect(), color)
    painter.end()
    return QIcon(image)


def lock_icon(locked):
    """鍵の絵。外れているときは、つるを持ち上げて片側を離す。"""
    image = QPixmap(32, 32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = theme.color("warning" if locked else "icon_off")
    painter.setPen(QPen(color, 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
    left, top = (10, 5) if locked else (17, 3)
    shackle = QPainterPath(QPointF(left, 16))
    shackle.lineTo(left, top+6)
    shackle.arcTo(left, top, 12, 12, 180, -180)
    shackle.lineTo(left+12, 16 if locked else 12)
    painter.drawPath(shackle)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawRoundedRect(QRectF(6, 15, 20, 14) if locked else QRectF(2, 15, 20, 14), 2, 2)
    painter.end()
    return QIcon(image)


class LockButton(QPushButton):
    """押すたびにロックとアンロックを切り替える鍵。"""

    def __init__(self, title):
        super().__init__(checkable=True)
        self.title = title
        self.setAutoDefault(False)
        self.setFixedSize(20, 22)
        self.setIconSize(QSize(16, 16))
        self.setObjectName("lock")
        self.setProperty("offReason", "基本姿勢に切り替え、要素のロックを外すと使えます")
        self.toggled.connect(self.show_state)
        self.show_state(False)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange:
            self.setIcon(lock_icon(self.isChecked()))       # 配色の切り替えに合わせる

    def show_state(self, locked):
        self.setIcon(lock_icon(locked))
        self.setToolTip(f"{self.title}はロック中です。押すと、値を変えられるようにします" if locked else
                        f"押すと{self.title}をロックし、値が変わらないようにします")


class ColorButton(QPushButton):
    """色だけを四角く示すボタン。"""

    def __init__(self, tip):
        super().__init__()
        self.color = "#00000000"
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_color(self, color):
        self.color = color
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_color(painter, self.rect(), self.color)
        painter.setPen(theme.color("accent" if self.hasFocus() or self.underMouse() else "swatch_edge"))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
        painter.end()


class RightPan:
    """右クリック候補を保持し、一度でもしきい値に達したらドラッグに固定する。"""

    def __init__(self, canvas, position):
        self.canvas = canvas
        self.origin = position
        self.axes = [(bar, bar.value(), not bar.isHidden()) for bar in canvas.bars]
        self.dragged = False

    def move(self, position):
        delta = position-self.origin
        if not self.dragged and delta.x()**2 + delta.y()**2 < 16**2:
            return
        self.dragged = True
        if any(enabled for _, _, enabled in self.axes):
            self.canvas.setCursor(Qt.CursorShape.ClosedHandCursor)
        for (bar, start, enabled), shift in zip(self.axes, (delta.x(), delta.y())):
            if enabled:
                bar.setValue(start-round(shift))


def section(parent, label, opened=True):
    box = QWidget()
    outer = QVBoxLayout(box)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(2)
    toggle = QPushButton(objectName="section", checkable=True)
    outer.addWidget(toggle)
    body = QWidget()
    outer.addWidget(body, 1)
    layout = QVBoxLayout(body)
    layout.setContentsMargins(2, 2, 2, 2)
    layout.setSpacing(4)

    box.label = label

    def expand(on):
        toggle.setText(("▾  " if on else "▸  ")+box.label)
        body.setVisible(on)
        box.setMaximumHeight(16777215 if on else toggle.sizeHint().height())
        if hasattr(parent, "sizes") and on:
            sizes = parent.sizes()
            sizes[parent.indexOf(box)] = max(140, parent.height()//3)
            parent.setSizes(sizes)

    def rename(text):
        box.label = text
        toggle.setText(toggle.text()[:3]+text)

    box.rename = rename
    parent.addWidget(box)
    toggle.toggled.connect(expand)
    toggle.setChecked(opened)
    expand(opened)
    return layout


def choices(layout, combo):
    """combo の選択肢をボタンで並べる。絵がある選択肢は、文字の代わりに絵を出す。"""
    group = QButtonGroup(combo)
    for i in range(combo.count()):
        title = combo.itemText(i)
        name, icon = title.split()[0], combo.itemIcon(i)
        b = QPushButton(name if icon.isNull() else "", checkable=True)
        if not icon.isNull():
            b.setIcon(icon)
            b.setIconSize(QSize(20, 20))
            b.setAccessibleName(name)
        b.setToolTip(title)
        b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        group.addButton(b, i)
        layout.addWidget(b)
    group.idClicked.connect(combo.setCurrentIndex)
    combo.currentIndexChanged.connect(lambda i: group.button(combo.currentIndex()).setChecked(True))
    group.button(combo.currentIndex()).setChecked(True)
    combo.buttons = group


def cross(painter, rect):
    """使えない色の印。どの色の上でも見えるよう、縁と内側の明るさを変える。"""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    m = min(rect.width(), rect.height())*.24
    area = QRectF(rect).adjusted(m, m, -m, -m)
    side = min(area.width(), area.height())
    area = QRectF(area.center().x()-side/2, area.center().y()-side/2, side, side)
    for color, width in (("#101722", max(3.5, side*.36)), ("#FFFFFF", max(1.3, side*.14))):
        painter.setPen(QPen(QColor(color), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(area.topLeft(), area.bottomRight())
        painter.drawLine(area.topRight(), area.bottomLeft())
    painter.restore()


class Swatches(QWidget):
    def __init__(self, pick):
        super().__init__()
        self.pick = pick
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.populate([], 4)

    def populate(self, entries, capacity, bad=None):
        """entries は (名前, 色) の列。bad は使えない色の番号と理由で、× を付けて選べなくする。"""
        self.entries, self.bad = entries, bad or {}
        self.columns = {4: 2, 16: 8, 64: 8, 256: 16}[capacity]
        self.rows = capacity//self.columns
        self.setFixedHeight(self.rows*(16 if capacity > 16 else 23))
        self.update()

    def cell(self):
        return min(36, max(1, self.width()//self.columns)), self.height()//self.rows

    def paintEvent(self, event):
        painter = QPainter(self)
        w, h = self.cell()
        for i in range(self.columns*(self.height()//h)):
            x, y = i%self.columns*w, i//self.columns*h
            painter.fillRect(x, y, w-1, h-1, theme.color("empty"))
            if i < len(self.entries):
                rect = QRect(x, y, w-1, h-1)
                paint_color(painter, rect, self.entries[i][1])
                if i in self.bad:
                    cross(painter, rect)
        painter.end()

    def entry(self, event):
        w, h = self.cell()
        x, y = int(event.position().x())//w, int(event.position().y())//h
        i = y*self.columns+x
        if x < self.columns and i < len(self.entries):
            return i

    def mouseMoveEvent(self, event):
        i = self.entry(event)
        text = "" if i is None else "  ".join(part for part in self.entries[i] if part)
        if i in self.bad:
            text += f"\n使えません: {self.bad[i]}"
        self.setCursor(Qt.CursorShape.ArrowCursor if i is None or i in self.bad else Qt.CursorShape.PointingHandCursor)
        QToolTip.showText(event.globalPosition().toPoint(), text, self)

    def mousePressEvent(self, event):
        i = self.entry(event)
        if i is not None and i not in self.bad and event.button() == Qt.MouseButton.LeftButton:
            self.pick(self.entries[i][1])
