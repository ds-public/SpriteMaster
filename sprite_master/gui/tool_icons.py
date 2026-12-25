"""ピクセル編集の道具と、メニューの絵。24×24 の座標で描き、画面の拡大率に合わせた寸法を用意する。"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QIcon, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF

from . import theme

SIDE = 20                               # 100% 表示での寸法
LINE, ACCENT = "text", "accent"          # 配色の用途の名前


def points(*pairs):
    return QPolygonF([QPointF(x, y) for x, y in pairs])


def tilt(p):
    """右上から左下へ傾けた、縦長の道具を描く向きにする。"""
    p.translate(12, 12)
    p.rotate(45)


def pen(p):
    tilt(p)
    p.setBrush(theme.color(ACCENT))
    p.drawRect(QRectF(-3, -7, 6, 12))
    p.setBrush(theme.color(LINE))
    p.drawRect(QRectF(-3, -11, 6, 4))
    p.drawPolygon(points((-3, 5), (3, 5), (0, 11)))


def eraser(p):
    p.drawLine(QPointF(9, 21), QPointF(22, 21))
    p.translate(11, 11)
    p.rotate(45)
    p.drawRoundedRect(QRectF(-5, -9, 10, 18), 1.5, 1.5)
    p.setBrush(theme.color(LINE))
    p.drawRoundedRect(QRectF(-5, 2, 10, 7), 1.5, 1.5)


def dropper(p):
    tilt(p)
    p.drawPolygon(points((-2.5, -2), (2.5, -2), (2.5, 6), (0, 11), (-2.5, 6)))
    p.setBrush(theme.color(LINE))
    p.drawRect(QRectF(-5, -4, 10, 2))
    p.drawRoundedRect(QRectF(-3, -12, 6, 8), 2.5, 2.5)


def bucket(p):
    p.save()
    p.translate(10, 12)
    p.rotate(-45)
    p.drawRect(QRectF(-6, -6, 12, 12))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(theme.color(ACCENT))
    p.drawPolygon(points((-5, -1), (1, 5), (-5, 5)))
    p.drawPolygon(points((-5, -1), (5, 5), (-5, 5)))
    p.restore()
    p.drawLine(QPointF(10, 11), QPointF(7, 2.5))
    p.setBrush(theme.color(ACCENT))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawPolygon(points((20.5, 12), (23, 18), (18, 18)))
    p.drawEllipse(QPointF(20.5, 18.5), 2.6, 2.6)


def line(p):
    p.drawLine(QPointF(5, 19), QPointF(19, 5))
    p.setBrush(theme.color(ACCENT))
    p.setPen(Qt.PenStyle.NoPen)
    for x, y in ((5, 19), (19, 5)):
        p.drawRect(QRectF(x-2.5, y-2.5, 5, 5))


def rectangle(p):
    p.drawRect(QRectF(3, 5, 18, 14))


def ellipse(p):
    p.drawEllipse(QRectF(2.5, 4.5, 19, 15))


def select(p):
    """矩形と見分けられるよう、四隅と破線で囲む。"""
    style = p.pen()
    style.setDashPattern([1.6, 1.6])
    style.setCapStyle(Qt.PenCapStyle.FlatCap)
    p.setPen(style)
    p.drawRect(QRectF(3, 4, 18, 16))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(theme.color(ACCENT))
    for x in (3, 21):
        for y in (4, 20):
            p.drawRect(QRectF(x-2, y-2, 4, 4))


def gradient(p):
    shade = QLinearGradient(3, 0, 21, 0)
    shade.setColorAt(0, theme.color(ACCENT))
    shade.setColorAt(1, theme.color("field"))
    p.setBrush(shade)
    p.drawRect(QRectF(3, 5, 18, 14))


def folder(p):
    p.drawPolygon(points((3, 19), (3, 5), (9, 5), (11, 8), (21, 8), (21, 19)))
    p.setBrush(theme.color(ACCENT))
    p.drawRect(QRectF(3, 11, 18, 8))


def trash(p):
    p.drawPolygon(points((5.5, 7), (18.5, 7), (17, 21), (7, 21)))
    p.drawLine(QPointF(3.5, 7), QPointF(20.5, 7))
    p.drawPolyline(points((9, 7), (9, 3.5), (15, 3.5), (15, 7)))
    for x in (10, 14):
        p.drawLine(QPointF(x, 11), QPointF(x, 17))


DRAW = dict(Folder=folder, Trash=trash, Stroke=pen, Erase=eraser, Pick=dropper, Fill=bucket, Line=line, Rectangle=rectangle,
            Ellipse=ellipse, Select=select, Gradient=gradient)


def tool_icon(tool):
    icon = QIcon()
    for scale in (1, 1.25, 1.5, 2, 3):
        side = round(SIDE*scale)
        image = QPixmap(side, side)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(side/24, side/24)
        painter.setPen(QPen(theme.color(LINE), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        DRAW[tool](painter)
        painter.end()
        icon.addPixmap(image)
    return icon
