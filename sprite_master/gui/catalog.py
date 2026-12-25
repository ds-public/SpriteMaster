"""プロジェクトフォルダ相対の一覧から対象を選ぶ。"""

from dataclasses import replace
from datetime import datetime
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel,
    QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from ..adapters import workspace
from ..core.model import Problem
from . import theme
from .tips import CATALOG, describe


def sprite_folders(root):
    """制作データのフォルダ。書き出した先のように、一覧には出さない場所も含める。"""
    found = set()
    for parent, dirs, files in os.walk(root):
        path = Path(parent)
        dirs[:] = [name for name in dirs if not name.startswith(".")]
        if path != root and path.name+".json" in files:
            try:
                workspace.kind_of((path/(path.name+".json")).read_bytes())
            except (OSError, Problem) as exc:
                if getattr(exc, "code", None) == "INVALID_SCHEMA":
                    continue
            found.add(path)
    return found


class FolderDialog(QDialog):
    """制作データのフォルダと、そこへたどる途中のフォルダだけを、階層のまま見せる。"""

    def __init__(self, window, root):
        super().__init__(window)
        self.setWindowTitle("制作データのフォルダを選ぶ")
        self.resize(560, 440)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(str(root), wordWrap=True, textFormat=Qt.TextFormat.PlainText))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        layout.addWidget(self.tree, 1)
        folders = sprite_folders(root)
        rows = {root: self.tree.invisibleRootItem()}
        for path in sorted(folders | {up for path in folders for up in path.parents if up.is_relative_to(root)},
                           key=lambda path: (len(path.parts), path.name.casefold())):
            if path != root:
                rows[path] = row = QTreeWidgetItem(rows[path.parent], [path.name])
                if path in folders:
                    row.setData(0, Qt.ItemDataRole.UserRole, path.relative_to(root).as_posix())
                else:
                    row.setForeground(0, theme.color("disabled"))           # 分類用のフォルダ
        self.tree.expandAll()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
        self.open_button = buttons.button(QDialogButtonBox.StandardButton.Open)
        layout.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.tree.currentItemChanged.connect(lambda *_: self.sync())
        self.tree.itemDoubleClicked.connect(lambda *_: self.target() and self.accept())
        self.sync()
        describe(self, CATALOG)

    def target(self):
        row = self.tree.currentItem()
        return row.data(0, Qt.ItemDataRole.UserRole) if row else None

    def sync(self):
        self.open_button.setEnabled(self.target() is not None)


def pick_folder(window, root):
    dialog = FolderDialog(window, root)
    chosen = dialog.target() if dialog.exec() else None
    dialog.deleteLater()
    return chosen


def choose(window):
    dialog = QDialog(window)
    dialog.setWindowTitle("制作データを開く")
    dialog.resize(720, 480)
    layout = QVBoxLayout(dialog)
    search = QLineEdit()
    search.setPlaceholderText("名前・階層で絞り込み")
    layout.addWidget(search)
    kind = QComboBox()
    for title, value in (("すべての種類", None), ("複合スプライト", "CompositeSprite"), ("パーティクル", "Particle")):
        kind.addItem(title, value)
    layout.addWidget(kind)
    tree = QTreeWidget()
    tree.setHeaderLabels(["対象", "種類", "内容", "定義の更新日時"])
    tree.setColumnWidth(0, 280)
    tree.setColumnWidth(1, 110)
    tree.setColumnWidth(2, 150)
    layout.addWidget(tree, 1)
    store = window.storage
    with store.access():
        for entry in store.list(related=True):
            path = entry["path"]
            directory = store.root/path
            try:
                count = len(list((directory/"Elements").glob("*.png")))
                motions = len(list((directory/"Animations").glob("*.json")))
                stamp = (directory/(entry["name"]+".json")).stat().st_mtime
                date = datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")
                summary = f"画像 {count}　動作 {motions}"
            except OSError as exc:
                summary, date = str(exc), ""
            title = kind.itemText(kind.findData(entry["type"])) if entry["type"] else "確認できません"
            row = QTreeWidgetItem([path, title, summary, date])
            row.setData(1, Qt.ItemDataRole.UserRole, entry["type"])
            row.setToolTip(1, entry.get("reason", ""))
            tree.addTopLevelItem(row)

    def filter_rows(_=None):
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            item.setHidden(search.text().casefold() not in item.text(0).casefold() or
                           kind.currentData() not in (None, item.data(1, Qt.ItemDataRole.UserRole)))

    search.textChanged.connect(filter_rows)
    kind.currentIndexChanged.connect(filter_rows)
    atlas = QPushButton("アトラス定義を開く（読み取り専用）…")
    atlas.clicked.connect(lambda: dialog.done(3))
    layout.addWidget(atlas)
    folder = QPushButton("フォルダを指定…")
    layout.addWidget(folder)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
    layout.addWidget(buttons)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    tree.itemDoubleClicked.connect(dialog.accept)
    folder.clicked.connect(lambda: dialog.done(2))
    describe(dialog, CATALOG, combos=[(kind, "一覧に出す種類を絞り込みます")])
    answer = dialog.exec()
    if answer == 3:
        window.output.run("open")
        return
    if answer == 2:
        return pick_folder(window, store.root)
    elif answer and tree.currentItem() and not tree.currentItem().isHidden():
        return tree.currentItem().text(0)


def create(window):
    store = window.storage
    dialog = QDialog(window)
    dialog.setWindowTitle("新規作成")
    layout = QFormLayout(dialog)
    layout.addRow("プロジェクトフォルダ", QLabel(str(store.root)))
    kind = QComboBox()
    kind.addItem("複合スプライト（親子関係のある要素を動かす）", "CompositeSprite")
    kind.addItem("パーティクル（独立したパーツを物理計算で動かす）", "Particle")
    layout.addRow("種類", kind)
    parent, name = QLineEdit(), QLineEdit()
    mode = QComboBox()
    mode.addItems(["通常合成", "加算合成"])
    group = QCheckBox("グループ透過")
    first = QCheckBox("作成後に最初の要素を追加")
    dest = QLabel()
    for label, widget in (("分類フォルダ", parent), ("名前", name), ("合成方式", mode),
                          ("透過", group), ("初期構成", first), ("作成先", dest)):
        layout.addRow(label, widget)

    def change_kind():
        particle = kind.currentData() == "Particle"
        for widget in (mode, group):
            layout.setRowVisible(widget, not particle)
        first.setText("作成後に最初のパーツを追加" if particle else "作成後に最初の要素を追加")

    kind.currentIndexChanged.connect(change_kind)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    layout.addRow(buttons)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)

    def target():
        return (parent.text()+"/" if parent.text() else "")+name.text()

    def update():
        from ..adapters.relocation import destination
        try:
            destination(store.root, target())
            dest.setText(target())
            enabled = True
        except (Problem, OSError) as exc:
            dest.setText(str(exc))
            enabled = False
        buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(enabled)

    name.textChanged.connect(update)
    parent.textChanged.connect(update)
    update()
    describe(dialog, CATALOG, combos=[
        (kind, "作るものの種類を選びます。後から変えることはできません"),
        (mode, "重ね方を選びます。加算は光の表現に向きます。後から変えられます")])
    if dialog.exec():
        # 新規作成の既定値は、保存済みの設定から読む
        if (store.fresh or window.project.needs(window.project.project.get("defaults", {}).get("palette"))) and not window.save_project():
            return
        with store.access(write=True, owned=True):
            doc = store.blank(target(), kind.currentData())
            if not doc.particle:
                doc = replace(doc, definition=dict(
                    doc.definition, blendMode="Additive" if mode.currentIndex() else "Alpha",
                    useGroupOpacity=group.isChecked()))
            store.create(doc)
        if window.load(target()) and first.isChecked():
            return True
