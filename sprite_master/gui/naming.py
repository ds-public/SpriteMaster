"""パレット、アニメーション、挙動の、ID、名前、説明を決める画面。"""

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QPlainTextEdit

from ..core.model import MEMO_LENGTH, NAME_LENGTH
from .tips import INFO, describe


def same_id(keys, what):
    """keys にある ID を使えない理由。大文字と小文字だけの違いも、同じとみなす。"""
    known = {key.casefold() for key in keys}
    return lambda key: f"同じ ID の{what}があります（大文字と小文字は区別しません）" if key.casefold() in known else ""


class NameDialog(QDialog):
    """ID が使えるものになるまで決定できない。名前と説明は省略できる。

    original は改名する前の ID、refusal は ID を使えない理由を返す関数、extra は加える欄の (名称, 部品)。
    """

    def __init__(self, parent, what, refusal, key="", name="", memo="", original=None, hyphen=True, extra=()):
        super().__init__(parent)
        self.what, self.refusal, self.original, self.hyphen = what, refusal, original, hyphen
        self.setWindowTitle(what+"情報")
        self.resize(520, 0)
        layout = QFormLayout(self)
        self.key = QLineEdit(key, maxLength=NAME_LENGTH, placeholderText=self.letters())
        self.name = QLineEdit(name, maxLength=NAME_LENGTH, placeholderText="日本語も使えます")
        self.memo = QPlainTextEdit(memo, placeholderText="省略できます。リストで、マウスを重ねると表示します", tabChangesFocus=True)
        self.memo.setFixedHeight(96)
        self.reason = QLabel(objectName="refusal", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.note = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        for label in (self.reason, self.note):       # 理由の有無で、入力中に画面の高さが変わらないようにする
            label.ensurePolished()
            label.setMinimumHeight(label.fontMetrics().lineSpacing()*2+10)
            label.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addRow(what+"ID", self.key)
        layout.addRow("", self.reason)
        layout.addRow(what+"名", self.name)
        layout.addRow(what+"説明", self.memo)
        layout.addRow("", self.note)
        for label, field in extra:
            layout.addRow(label, field)
        buttons = QDialogButtonBox()
        self.ok = buttons.addButton("決定", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("キャンセル", QDialogButtonBox.ButtonRole.RejectRole)
        layout.addRow(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        for field in (self.key, self.name, self.memo):
            field.textChanged.connect(self.check)
        self.check()
        describe(self, INFO)

    def letters(self):
        return "半角英数字、ハイフン（-）、アンダースコア（_）" if self.hyphen else "半角英数字とアンダースコア（_）"

    def problem(self):
        key = self.key.text()
        if key == self.original:
            return ""           # 以前に付けた、いまは使えない文字を含む ID も、そのまま使える
        if not key:
            return f"{self.what}IDを入力してください"
        if not re.fullmatch("[A-Za-z0-9_-]+" if self.hyphen else "[A-Za-z0-9_]+", key):
            return f"使えない文字があります。{self.letters()}だけで入力してください。空白も使えません"
        # 大文字と小文字だけを変える改名も、これまでどおり受け付けない
        return self.refusal(key)

    def trouble(self):
        """名前か説明を使えない理由。"""
        if any(ord(c) < 32 for c in self.name.text()):
            return f"{self.what}名に使えない文字（タブなど）があります"
        length = len(self.memo.toPlainText())
        return f"{self.what}説明を {MEMO_LENGTH} 文字以内にしてください（現在 {length} 文字）" if length > MEMO_LENGTH else ""

    def check(self):
        text, bad = self.problem(), self.trouble()
        self.reason.setText(text)
        self.note.setObjectName("refusal" if bad else "")
        self.note.style().unpolish(self.note)
        self.note.style().polish(self.note)
        self.note.setText(bad or f"名前と説明は省略できます。名前が空のときは、{self.what}IDを表示に使います")
        self.ok.setEnabled(not text and not bad)

    def values(self):
        return self.key.text(), self.name.text().strip(), self.memo.toPlainText().strip()
