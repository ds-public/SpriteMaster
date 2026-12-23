"""起動時のプロジェクトの選択と、最近開いたプロジェクトの記録。"""

import json
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
)

from . import theme
from .tips import KEY as TIPS_KEY, START, Tips, describe

LIMIT = 10
KEY = "roots/recent"


def settings():
    return QSettings("SpriteMaster", "Editor")


def recent_roots(store=None):
    """記録が壊れていても起動を妨げないよう、読めない値は無視する。"""
    try:
        names = json.loads((store or settings()).value(KEY, "[]", str))
    except ValueError:
        return []
    return [name for name in names if isinstance(name, str)][:LIMIT] if isinstance(names, list) else []


def remember_root(path, store=None):
    store = store or settings()
    name = str(Path(path).resolve())
    names = [name, *(item for item in recent_roots(store) if item.casefold() != name.casefold())]
    store.setValue(KEY, json.dumps(names[:LIMIT], ensure_ascii=False))


class RootDialog(QDialog):
    """最近開いたプロジェクトから選ぶ。見つからないフォルダは選べない状態で残す。"""

    def __init__(self, names):
        super().__init__()
        theme.apply(settings().value(theme.KEY, "", str))
        self.setStyleSheet(theme.style())
        self.setWindowTitle("SpriteMaster　プロジェクトを開く")
        self.resize(640, 380)
        self.path = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("プロジェクトフォルダを選んでください。制作データをまとめるフォルダです。空のフォルダも選べます。", wordWrap=True))
        self.rows = QListWidget()
        for name in names:
            found = Path(name).is_dir()
            row = QListWidgetItem(name if found else f"{name}　（見つかりません）")
            row.setData(Qt.ItemDataRole.UserRole, name)
            if not found:
                row.setFlags(Qt.ItemFlag.NoItemFlags)
            self.rows.addItem(row)
        layout.addWidget(self.rows, 1)
        browse = QPushButton("別のフォルダを選ぶ…")
        browse.setAutoDefault(False)
        browse.clicked.connect(self.browse)
        layout.addWidget(browse)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
        self.open_button = buttons.button(QDialogButtonBox.StandardButton.Open)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.rows.itemActivated.connect(lambda _: self.accept())
        self.rows.currentItemChanged.connect(lambda *_: self.sync())
        for i in range(self.rows.count()):
            if self.rows.item(i).flags():
                self.rows.setCurrentRow(i)
                break
        self.sync()
        Tips.enabled = settings().value(TIPS_KEY, True, bool)
        describe(self, START)

    def sync(self):
        row = self.rows.currentItem()
        self.path = row.data(Qt.ItemDataRole.UserRole) if row and row.flags() else None
        self.open_button.setEnabled(self.path is not None)

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "プロジェクトを開く", self.path or "")
        if path:
            self.path = path
            self.done(QDialog.DialogCode.Accepted)


def choose_root():
    names = recent_roots()
    if not names:
        return QFileDialog.getExistingDirectory(None, "プロジェクトフォルダ（制作データをまとめるフォルダ）を選択")
    dialog = RootDialog(names)
    return dialog.path if dialog.exec() else None
