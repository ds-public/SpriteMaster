"""ヘルプ。付属のページは既定のブラウザで開く。"""

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPlainTextEdit, QTabWidget, QVBoxLayout

from .. import __version__
from ..core.colors import VERSION
from .tips import HELP, describe

ROOT = Path(__file__).resolve().parents[2]
ICON = Path(__file__).with_name("sprite_master.png")
PAGES = {"マニュアル": "Manual/index.html", "診断の見方": "Manual/trouble.html",
         "リリースノート": "ReleaseNote/index.html", "仕様書": "documents/01-Specification.md"}


def open_page(label):
    path = ROOT/PAGES[label]
    if not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
        raise ValueError(f"{label}を開けません　{path}")


class About(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("このソフトウェアについて")
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.setSpacing(24)
        layout.addLayout(row)
        icon = QLabel()
        ratio = self.devicePixelRatioF()
        # 元の絵の画素をぼかさずに拡大する
        image = QPixmap(str(ICON)).scaled(round(96*ratio), round(96*ratio))
        image.setDevicePixelRatio(ratio)
        icon.setPixmap(image)
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        row.addLayout(text, 1)
        name = QLabel("SpriteMaster")
        name.setStyleSheet("font-size:26px; font-weight:bold;")
        text.addWidget(name)
        for line in (f"Version {__version__}", f"制作データの形式　版 {VERSION}", "人と AI が共同で 2D スプライトを作るツール",
                     "ライセンス　MIT", "Copyright (c) 2026 DS-Works"):
            text.addWidget(QLabel(line))
        text.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        license_button = buttons.addButton("ライセンス全文", QDialogButtonBox.ButtonRole.ActionRole)
        license_button.setAutoDefault(False)
        license_button.clicked.connect(lambda: License(self).exec())
        layout.addWidget(buttons)
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        describe(self, HELP)


class License(QDialog):
    """ライセンス文を言語ごとのタブで示す。法的な効力を持つのは英語の原文。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("MIT ライセンス")
        self.resize(680, 520)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        for label, name in (("日本語（参考訳）", "LICENSE.ja.txt"), ("English", "LICENSE.txt")):
            try:
                text = (ROOT/name).read_text("utf8")
            except (OSError, UnicodeDecodeError):
                text = f"ライセンス文を読み込めません\n{ROOT/name}"
            self.tabs.addTab(QPlainTextEdit(text, readOnly=True), label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        describe(self)


def show_errors(window):
    dialog = QDialog(window)
    dialog.setWindowTitle("エラーの履歴")
    dialog.resize(640, 360)
    layout = QVBoxLayout(dialog)
    lines = [f"{time}　{text}" for time, text in reversed(window.statusBar().errors)]
    layout.addWidget(QPlainTextEdit("\n".join(lines) or "起動してからのエラーはありません", readOnly=True))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    describe(dialog)
    dialog.exec()
