"""ライトモードとダークモードの切り替えを確認する。"""

from pathlib import Path
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication
import pytest

from sprite_master.adapters.storage import Storage
from sprite_master.gui import theme
from sprite_master.gui.color_picker import ColorPicker
from sprite_master.gui.palette import PaletteDialog
from sprite_master.gui.start import RootDialog
from test_p2 import work
from test_p3_gui import window


@pytest.fixture(autouse=True)
def restore(qapp):
    yield
    theme.apply(theme.DARK)


def actions(win):
    return {a.text(): a for a in win.layout_menu.actions() if a.text() in ("ライトモード", "ダークモード")}


def corner(widget):
    return widget.grab().toImage().pixelColor(3, 3).name().upper()


def contrast(a, b):
    def light(name):
        parts = [QColor(name).redF(), QColor(name).greenF(), QColor(name).blueF()]
        r, g, b = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in parts]
        return .2126*r+.7152*g+.0722*b
    high, low = sorted((light(a), light(b)), reverse=True)
    return (high+.05)/(low+.05)


def test_switch_and_remember(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show()
        items = actions(win)
        assert list(items) == ["ライトモード", "ダークモード"]
        win.layout_menu.aboutToShow.emit()
        assert items["ダークモード"].isChecked() and not items["ライトモード"].isChecked()      # 既定
        dark = corner(win.preview), win.tools.itemIcon(0).pixmap(20, 20).toImage()
        items["ライトモード"].trigger()
        assert items["ライトモード"].isChecked() and not items["ダークモード"].isChecked()
        light = corner(win.preview), win.tools.buttons.button(0).icon().pixmap(20, 20).toImage()
        assert dark[0] != light[0] and dark[1] != light[1]
        assert not win.session.dirty
        again = window(store, qtbot)                  # 次に開いたときも引き継ぐ
        again.layout_menu.aboutToShow.emit()
        assert theme.current == theme.LIGHT and actions(again)["ライトモード"].isChecked()
        dialog = RootDialog([])                       # 主画面より先に開く画面にも使う
        qtbot.addWidget(dialog)
        assert corner(dialog) == theme.code("window")
        items["ダークモード"].trigger()
        assert (corner(win.preview), win.tools.itemIcon(0).pixmap(20, 20).toImage()) == dark


def test_open_dialogs_follow(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        dialogs = [PaletteDialog(win), ColorPicker(win, "色", "#FF102030", lambda _: None)]
        for name in (theme.LIGHT, theme.DARK):
            win.set_theme(name)
            assert [corner(d) for d in dialogs] == [theme.code("dialog"), theme.code("window")]


def test_error_keeps_highlight(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.statusBar().fail("失敗しました")
        win.set_theme(theme.LIGHT)
        assert theme.code("error") in win.statusBar().styleSheet()
        assert win.statusBar().currentMessage() == "失敗しました"
        win.statusBar().showMessage("保存しました")
        assert not win.statusBar().styleSheet()


def test_unknown_setting_is_dark(qapp):
    for name in ("", "blue", None):
        theme.apply(name)
        assert theme.current == theme.DARK


@pytest.mark.parametrize("text, back", [
    ("text", "window"), ("text", "field"), ("label", "panel"), ("label", "window"), ("button_text", "button"),
    ("button_text", "checked"), ("hover_text", "hover"), ("title", "panel"), ("accent", "field"),
    ("warning", "window"), ("warning", "field"), ("error", "window"), ("hint", "dialog"), ("tip_text", "tip"),
    ("tooltip_text", "tip"), ("message", "canvas"), ("notice", "canvas"), ("header_text", "header"), ("text", "cells"),
    ("first_text", "first"),
    *((text, back) for text in ("button_text", "label") for back in ("once_fill", "loop_fill", "still_fill")),
])
@pytest.mark.parametrize("name", [theme.LIGHT, theme.DARK])
def test_text_is_readable(qapp, name, text, back):
    theme.apply(name)
    assert contrast(theme.code(text), theme.code(back)) >= 4.5


@pytest.mark.parametrize("name", [theme.LIGHT, theme.DARK])
def test_selected_text_is_readable(qapp, name):
    theme.apply(name)
    assert contrast("#FFFFFF", theme.code("selected")) >= 4.5
    # タイムラインのひし形は文字より大きいため、図形の基準で確認する
    for mark, back in (("key", "cell"), ("key_active", "cell"), ("event", "cell"), ("key_selected", "selected"),
                       ("pivot", "canvas"), ("anchor", "canvas"), ("screen_edge", "canvas"),
                       ("once", "canvas"), ("loop", "canvas"), ("signal", "canvas"), ("still", "canvas")):
        assert contrast(theme.code(mark), theme.code(back)) >= 3, mark


def test_names_are_used_and_defined():
    gui = Path(theme.__file__).parent
    source = "\n".join(p.read_text("utf8") for p in gui.glob("*.py") if p.name != "theme.py")
    quoted = set(re.findall(r'"([a-zR_]+)"', source))
    styled = set(re.findall(r"\$([a-z_]+)", theme.STYLE.template))
    assert styled-{"check", *theme.IMAGES} <= set(theme.COLORS) and set(theme.COLORS) <= quoted | styled | {"error"}


@pytest.mark.parametrize("name", [theme.LIGHT, theme.DARK])
def test_style_images_exist(qapp, name):
    theme.apply(name)
    paths = re.findall(r'url\("([^"]+)"\)', theme.style())
    assert len(set(paths)) == 1+len(theme.IMAGES) and all(Path(p).is_file() for p in paths)
