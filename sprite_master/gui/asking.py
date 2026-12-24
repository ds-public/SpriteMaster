"""ボタンの名前で答えを選ぶ確認画面。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

ROLES = (QMessageBox.ButtonRole.AcceptRole, QMessageBox.ButtonRole.DestructiveRole)


def build(parent, title, text, more, names, cancel):
    """(画面, names に対応するボタン) を返す。Esc と閉じるボタンは cancel とみなす。"""
    box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=parent)
    # AI が渡した文字列を、書式として解釈させない
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setInformativeText(more)
    buttons = [box.addButton(name, role) for name, role in zip(names, ROLES)]
    box.setEscapeButton(box.addButton(cancel, QMessageBox.ButtonRole.RejectRole))
    box.setDefaultButton(buttons[0])
    return box, buttons


def choose(parent, title, text, more, *names, cancel="キャンセル"):
    """選んだボタンの番号を返す。やめたら None。"""
    box, buttons = build(parent, title, text, more, names, cancel)
    box.exec()
    return next((i for i, button in enumerate(buttons) if button is box.clickedButton()), None)
