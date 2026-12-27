"""答えを選ぶ確認画面と、「決定」「キャンセル」の並ぶ画面。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialogButtonBox, QInputDialog, QMessageBox

DECIDE = "決定"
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


def rename_ok(dialog):
    """Qt が作る画面でも、「キャンセル」と並ぶ「OK」を「決定」と示す。"""
    kinds = QDialogButtonBox.StandardButton
    for box in dialog.findChildren(QDialogButtonBox):
        if box.button(kinds.Ok) and box.button(kinds.Cancel):
            box.button(kinds.Ok).setText(DECIDE)


def decision_buttons():
    """「決定」と「キャンセル」。"""
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(DECIDE)
    return buttons


class InputDialog(QInputDialog):
    """値を 1 つ入力する画面。QInputDialog の同名の関数と同じく (値, 決定したか) を返す。"""

    def __init__(self, parent, title, label):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setLabelText(label)

    def answer(self, read):
        # 入力の種類と値を決める前にボタンへ触れると、数値の入力でボタンが無効のままになる
        self.setOkButtonText(DECIDE)
        try:
            return bool(self.exec()), read()
        finally:
            self.deleteLater()

    @staticmethod
    def getText(parent, title, label, text=""):
        dialog = InputDialog(parent, title, label)
        dialog.setTextValue(text)
        ok, value = dialog.answer(dialog.textValue)
        return (value if ok else ""), ok

    @staticmethod
    def getItem(parent, title, label, items, current=0, editable=True):
        dialog = InputDialog(parent, title, label)
        dialog.setComboBoxItems(items)
        dialog.setComboBoxEditable(editable)
        if items:
            dialog.setTextValue(items[current])
        ok, value = dialog.answer(dialog.textValue)
        return value, ok

    @staticmethod
    def getInt(parent, title, label, value, low, high):
        dialog = InputDialog(parent, title, label)
        dialog.setInputMode(QInputDialog.InputMode.IntInput)
        dialog.setIntRange(low, high)
        dialog.setIntValue(value)
        ok, value = dialog.answer(dialog.intValue)
        return value, ok
