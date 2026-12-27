"""プロジェクトフォルダ相対の一覧から対象を選ぶ。"""

from dataclasses import replace
from datetime import datetime
from html import escape
import os
from pathlib import Path
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from ..adapters import workspace
from ..adapters.relocation import destination
from ..core.model import Problem
from . import theme
from .start import name_and_memo, values_problem
from .tips import CATALOG, DESCRIBE, describe

MEMO_HINT = "省略できます。「開く」の一覧とタブで、マウスを重ねると表示します"


def plain(text):
    """ツールチップに、書式と解釈させずにそのまま示す。"""
    return f'<p style="white-space:pre-wrap">{escape(text)}</p>' if text else ""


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
    dialog.resize(860, 480)
    layout = QVBoxLayout(dialog)
    search = QLineEdit()
    search.setPlaceholderText("名前・階層で絞り込み")
    layout.addWidget(search)
    kind = QComboBox()
    for title, value in (("すべての種類", None), ("複合スプライト", "CompositeSprite"), ("パーティクル", "Particle")):
        kind.addItem(title, value)
    layout.addWidget(kind)
    tree = QTreeWidget()
    tree.setHeaderLabels(["対象", "種類", "名前", "内容", "定義の更新日時"])
    tree.setColumnWidth(0, 280)
    tree.setColumnWidth(1, 110)
    tree.setColumnWidth(2, 180)
    tree.setColumnWidth(3, 130)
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
            row = QTreeWidgetItem([path, title, entry.get("displayName", ""), summary, date])
            for column in (0, 2):
                row.setToolTip(column, plain(entry.get("memo", "")))
            row.setData(1, Qt.ItemDataRole.UserRole, entry["type"])
            row.setToolTip(1, entry.get("reason", ""))
            tree.addTopLevelItem(row)

    def filter_rows(_=None):
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            item.setHidden(search.text().casefold() not in (item.text(0)+"\n"+item.text(2)).casefold() or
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


class CreateDialog(QDialog):
    """新しい制作対象の種類、名前と説明、保存する場所を決める。"""

    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("新規作成")
        self.resize(660, 0)
        self.root = window.storage.root
        layout = QFormLayout(self)
        layout.addRow("プロジェクトフォルダ", QLabel(str(self.root), textFormat=Qt.TextFormat.PlainText))
        self.kind = QComboBox()
        self.kind.addItem("複合スプライト（親子関係のある要素を動かす）", "CompositeSprite")
        self.kind.addItem("パーティクル（独立したパーツを物理計算で動かす）", "Particle")
        self.name, self.memo = name_and_memo(hint=MEMO_HINT)
        self.parent_folder = QLineEdit(placeholderText="省略できます。半角英数字、ハイフン、アンダースコア（/ で区切ると階層になります）")
        self.folder = QLineEdit(placeholderText="半角英数字、ハイフン、アンダースコア")
        self.mode = QComboBox()
        self.mode.addItems(["通常合成", "加算合成"])
        self.group = QCheckBox("グループ透過")
        self.first = QCheckBox("作成後に最初の要素を追加")
        self.dest = QLabel(wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        for label, widget in (("種類", self.kind), ("名前", self.name), ("説明", self.memo),
                              ("分類フォルダ", self.parent_folder), ("保存フォルダ", self.folder), ("合成方式", self.mode),
                              ("透過", self.group), ("初期構成", self.first), ("作成先", self.dest)):
            layout.addRow(label, widget)
        # OK を押せない理由は、ボタンの左の空いた場所に示す
        self.reason = QLabel(objectName="refusal", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        bottom = QHBoxLayout()
        bottom.addWidget(self.reason, 1)
        bottom.addWidget(buttons)
        layout.addRow(bottom)
        # 理由が 2 行になっても、入力中に画面の高さが変わらないようにする
        self.reason.setMinimumHeight(self.reason.fontMetrics().lineSpacing()*2+6)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.kind.currentIndexChanged.connect(self.change_kind)
        for field in (self.name, self.memo, self.parent_folder, self.folder):
            field.textChanged.connect(self.check)
        self.check()
        describe(self, CATALOG, combos=[
            (self.kind, "作るものの種類を選びます。後から変えることはできません"),
            (self.mode, "重ね方を選びます。加算は光の表現に向きます。後から変えられます")])

    def change_kind(self):
        particle = self.kind.currentData() == "Particle"
        for widget in (self.mode, self.group):
            self.layout().setRowVisible(widget, not particle)
        self.first.setText("作成後に最初のパーツを追加" if particle else "作成後に最初の要素を追加")

    def target(self):
        parent = self.parent_folder.text()
        return (parent+"/" if parent else "")+self.folder.text()

    def problem(self):
        """OK を押せない理由。使えない文字は、ほかの欄が空でもすぐに示す。"""
        parent, folder = self.parent_folder.text(), self.folder.text()
        rule = "に使えない文字があります。全角文字は使えません。半角英数字、ハイフン、アンダースコアで入力してください"
        if parent:
            try:
                known = workspace.safe(self.root, parent).is_dir()
            except (Problem, OSError):
                known = False
            # 以前に作った日本語名などの分類フォルダは、そのまま使える
            if not known and not re.fullmatch("[A-Za-z0-9_/-]+", parent):
                return "分類フォルダ"+rule
        if folder and not re.fullmatch("[A-Za-z0-9_-]+", folder):
            return "保存フォルダ"+rule
        if text := values_problem(self.name, self.memo, "名前"):
            return text
        if not folder:
            return "保存フォルダを入力してください"
        try:
            destination(self.root, self.target())
        except Problem as exc:
            if exc.code == "ALREADY_EXISTS":
                return "同じ場所に、フォルダか制作データがあります。別の名前にしてください"
            return "この分類フォルダか保存フォルダの名前は使えません。別の名前にしてください"
        except OSError as exc:
            return str(exc)
        return ""

    def check(self):
        text = self.problem()
        self.dest.setText(self.target())
        self.reason.setText(text)
        self.ok.setEnabled(not text)

    def values(self):
        return dict(name=self.name.text().strip(), memo=self.memo.toPlainText().strip())


def create(window):
    store = window.storage
    dialog = CreateDialog(window)
    if dialog.exec():
        # 新規作成の既定値は、保存済みの設定から読む
        if (store.fresh or window.project.needs(window.project.project.get("defaults", {}).get("palette"))) and not window.save_project():
            return
        with store.access(write=True, owned=True):
            doc = store.blank(dialog.target(), dialog.kind.currentData(), **dialog.values())
            if not doc.particle:
                doc = replace(doc, definition=dict(
                    doc.definition, blendMode="Additive" if dialog.mode.currentIndex() else "Alpha",
                    useGroupOpacity=dialog.group.isChecked()))
            store.create(doc)
        if window.load(dialog.target()) and dialog.first.isChecked():
            return True


class DescriptionDialog(QDialog):
    """制作対象の名前と説明を変える。フォルダとファイルの名前は変えない。"""

    def __init__(self, window, target, definition):
        super().__init__(window)
        self.setWindowTitle("名前と説明")
        self.resize(560, 0)
        layout = QFormLayout(self)
        # 0.8.2 までに作ったものには名前がないため、フォルダ名を初期値にする
        self.name, self.memo = name_and_memo(definition.get("name", target.split("/")[-1]), definition.get("memo", ""), MEMO_HINT)
        layout.addRow("保存先", QLabel(target, wordWrap=True, textFormat=Qt.TextFormat.PlainText))
        layout.addRow("名前", self.name)
        layout.addRow("説明", self.memo)
        self.reason = QLabel(objectName="refusal", wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        bottom = QHBoxLayout()
        bottom.addWidget(self.reason, 1)
        bottom.addWidget(buttons)
        layout.addRow(bottom)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.name.textChanged.connect(self.check)
        self.memo.textChanged.connect(self.check)
        self.check()
        describe(self, DESCRIBE)

    def check(self):
        text = values_problem(self.name, self.memo, "名前")
        self.reason.setText(text)
        self.ok.setEnabled(not text)

    def values(self):
        return dict(name=self.name.text().strip(), memo=self.memo.toPlainText().strip())


def edit_description(window):
    session = window.session
    session.check_editable()
    definition = session.doc.definition
    dialog = DescriptionDialog(window, session.base.target, definition)
    if dialog.exec():
        values = dialog.values()
        if values != dict(name=definition.get("name"), memo=definition.get("memo", "")):
            window.operate(dict(type="SetDescription", **values))
