"""チェックボックスの枠、ピクセル編集のカーソル、描画色の表示を確認する。"""

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QCheckBox, QStyle, QStyleOptionButton
import pytest

from sprite_master.adapters.storage import Storage
from sprite_master.gui.canvas import cursor_color
from sprite_master.gui.panels import ColorButton
from sprite_master.gui.window import STYLE
from test_p2 import work
from test_p3_gui import window


@pytest.mark.parametrize("seconds, color", [
    (0, (255, 0, 0, 255)), (.25, (255, 0, 0, 128)), (.5, (0, 255, 0, 0)), (1, (0, 255, 0, 255)),
    (1.5, (0, 0, 255, 0)), (2, (0, 0, 255, 255)), (2.5, (255, 0, 0, 0)), (2.75, (255, 0, 0, 128)), (3, (255, 0, 0, 255)),
])
def test_cursor_color_cycles_in_three_seconds(seconds, color):
    assert cursor_color(seconds).getRgb() == color


def test_pixel_cursor(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        canvas = win.canvas
        canvas.zoom_to(16)
        area = canvas.area()
        assert canvas.cursor().shape() == Qt.CursorShape.ArrowCursor and canvas.cursor_rect() is None
        plain = canvas.grab().toImage()
        qtbot.mouseMove(canvas, area.topLeft()+QPoint(16*2+5, 16*3+5))
        canvas.set_hover(area.topLeft()+QPoint(16*2+5, 16*3+5))
        rect = canvas.cursor_rect()
        assert rect.topLeft() == area.topLeft()+QPoint(32, 48) and rect.width() == rect.height() == 16
        assert canvas.blink.isActive()
        image = canvas.grab().toImage()
        ratio = image.devicePixelRatio()
        at = lambda source, x, y: source.pixelColor(round(x*ratio), round(y*ratio))
        assert at(image, rect.x()+8, rect.y()) != at(plain, rect.x()+8, rect.y())
        for x, y in ((1, 1), (15, 15), (8, 8)):       # 指しているピクセルの中は隠さない
            assert at(image, rect.x()+x, rect.y()+y) == at(plain, rect.x()+x, rect.y()+y)
        canvas.set_hover(area.topLeft()-QPoint(5, 5))
        assert canvas.cursor_rect() is None
        canvas.leaveEvent(QEvent(QEvent.Type.Leave))
        assert canvas.hover is None and not canvas.blink.isActive()


@pytest.mark.parametrize("color, white, gray", [
    ("#00000000", "#FFFFFF", "#BFCDE0"), ("#FF102030", "#102030", "#102030"), ("#80FF0000", "#FF7F7F", "#DF6670"),
])
def test_color_button_shows_alpha(qtbot, color, white, gray):
    button = ColorButton("色")
    qtbot.addWidget(button)
    button.resize(48, 28)
    button.set_color(color)
    image = button.grab().toImage()
    ratio = image.devicePixelRatio()
    for (x, y), wanted in (((18, 6), white), ((6, 6), gray)):
        found, wanted = image.pixelColor(round(x*ratio), round(y*ratio)), QColor(wanted)
        assert max(abs(a-b) for a, b in zip(found.getRgb(), wanted.getRgb())) <= 2


def test_picking_transparent_updates_swatch(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.canvas.picked.emit("#00000000")
        assert win.swatch.color == win.canvas.pen == "#00000000"


def test_checkbox_border_is_visible(qtbot):
    box = QCheckBox("ブレンド")
    qtbot.addWidget(box)
    box.setStyleSheet(STYLE)
    box.resize(120, 28)
    box.show()

    def edge():
        option = QStyleOptionButton()
        box.initStyleOption(option)
        rect = box.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, box)
        image = box.grab().toImage()
        ratio = image.devicePixelRatio()
        return [image.pixelColor(round((rect.x()+x)*ratio), round(rect.center().y()*ratio)).lightness() for x in range(3)], image

    levels, empty = edge()
    assert max(levels) > 200
    box.setChecked(True)
    assert edge()[1] != empty
    assert Path(STYLE.split('url("')[1].split('"')[0]).is_file()
