"""「キャンセル」と並ぶ確定のボタンが、どの画面でも「決定」になることを確認する。"""

from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPushButton

import sprite_master.gui
from sprite_master.adapters.storage import Storage
from sprite_master.gui import catalog, dialogs, help as help_module
from sprite_master.gui.asking import InputDialog
from sprite_master.gui.image_size import SizeDialog
from sprite_master.gui.output import Options
from test_p2 import work
from test_p3_gui import window

KINDS = QDialogButtonBox.StandardButton


def labels(dialog):
    return [b.text().replace("&", "") for b in dialog.findChildren(QPushButton)]


def test_no_screen_makes_its_own_ok():
    """新しい画面が「OK」「キャンセル」を直接作らず、共通の部品を使う。"""
    for path in Path(sprite_master.gui.__file__).parent.glob("*.py"):
        text = path.read_text("utf8")
        if path.name != "asking.py":
            assert "QInputDialog" not in text and "QDialogButtonBox.StandardButton.Ok |" not in text, path.name
        if "QMessageBox.StandardButton.Ok |" in text:
            assert "rename_ok(box)" in text, path.name


def test_own_dialogs(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        made = [catalog.CreateDialog(win), catalog.DescriptionDialog(win, "Mini", {}), Options(win, win.session.doc),
                SizeDialog(win, "寸法", (8, 8), (64, 64))]
        for dialog in made:
            assert "決定" in labels(dialog) and "OK" not in labels(dialog)
        about = help_module.About(win)
        assert "OK" in labels(about) and "決定" not in labels(about)    # 閉じるだけの画面は変えない


@pytest.mark.parametrize("ask, press, expected", [
    (lambda: InputDialog.getText(None, "題", "欄", "初期"), "決定", ("初期", True)),
    (lambda: InputDialog.getText(None, "題", "欄", "初期"), "Cancel", ("", False)),
    (lambda: InputDialog.getItem(None, "題", "欄", ["甲", "乙"], 1, False), "決定", ("乙", True)),
    (lambda: InputDialog.getInt(None, "題", "欄", 5, 1, 9), "決定", (5, True)),
    (lambda: dialogs.choose_color(None, "色", "#FF102030"), "決定", None)])
def test_dialogs_made_by_qt(qtbot, ask, press, expected):
    seen, enabled = [], []

    def click():
        dialog = QApplication.activeModalWidget()
        box = dialog.findChild(QDialogButtonBox)
        seen.extend(labels(box))
        enabled.append(box.button(KINDS.Ok).isEnabled())
        box.button(KINDS.Ok if press == "決定" else KINDS.Cancel).click()
        if dialog.isVisible():          # 押せなければ、待ち続けずに失敗させる
            dialog.reject()

    QTimer.singleShot(0, click)
    result = ask()
    assert enabled == [True] and "決定" in seen and "OK" not in seen
    assert result == expected if expected else result.name() == "#102030"
