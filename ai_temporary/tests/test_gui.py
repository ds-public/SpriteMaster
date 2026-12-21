"""Qt の起動・日本語のラベル・イベント処理を確認する。"""

import os
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QLabel


def test_window(qapp, qtbot):
    label = QLabel("日本語表示の確認")
    qtbot.addWidget(label)
    # offscreen は Windows のシステムフォントを自動列挙しない。
    if qapp.platformName() == "offscreen":
        font = Path(os.environ["WINDIR"]) / "Fonts" / "meiryo.ttc"
        font_id = QFontDatabase.addApplicationFont(str(font))
        assert font_id >= 0, font
        label.setFont(QFont(QFontDatabase.applicationFontFamilies(font_id)[0]))
    label.show()
    qtbot.waitUntil(label.isVisible)
    assert all(label.fontMetrics().inFontUcs4(ord(c)) for c in label.text())
    QTimer.singleShot(50, label.close)
    qtbot.waitUntil(label.isHidden)
