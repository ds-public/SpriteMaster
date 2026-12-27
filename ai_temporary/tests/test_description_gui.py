"""複合スプライトとパーティクルの、名前と説明を確認する。"""

import json
import shutil

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QDialog, QPushButton

from sprite_master.adapters.storage import Storage
from sprite_master.application.editing import apply
from sprite_master.core.model import Problem
from sprite_master.gui import catalog, theme
from sprite_master.gui.tips import NAME_BUTTON, message
from sprite_master.gui.window import Window
from test_p1 import cli
from test_p2 import REF, ops


@pytest.fixture
def root(tmp_path):
    shutil.copytree(REF/"Tree", tmp_path/"Tree")
    return tmp_path


@pytest.fixture
def win(root, qtbot):
    with Storage(root).editor() as store:
        window = Window(store)
        qtbot.addWidget(window)
        assert window.load("Tree")
        yield window


def data(root, target="Tree"):
    return json.loads((root/target/f"{target.split('/')[-1]}.json").read_text("utf8"))


def test_reason_beside_ok(win, qtbot):
    (win.storage.root/"既存").mkdir()
    dialog = catalog.CreateDialog(win)
    qtbot.addWidget(dialog)
    for name, parent, folder, expected in (
            ("", "", "", "名前を入力"), ("  ", "", "Hero", "名前を入力"), ("勇者", "", "", "保存フォルダを入力"),
            ("", "", "勇者", "保存フォルダに使えない文字"), ("勇者", "", "Ｈｅｒｏ", "保存フォルダに使えない文字"),
            ("勇者", "敵", "Hero", "分類フォルダに使えない文字"), ("勇者", "", "Tree", "同じ場所"),
            ("勇者", "", "CON", "使えません"), ("勇者", "A//B", "Hero", "使えません"),
            ("勇者", "", "Hero", ""), ("勇者", "Players/Blue", "Hero", ""), ("勇者", "既存", "Hero", "")):
        dialog.name.setText(name)
        dialog.parent_folder.setText(parent)
        dialog.folder.setText(folder)
        assert expected in dialog.reason.text() and bool(expected) == bool(dialog.reason.text()), (name, parent, folder)
        assert dialog.ok.isEnabled() == (not expected)
    dialog.memo.setPlainText("あ"*1001)
    assert "説明を 1000 文字以内" in dialog.reason.text() and not dialog.ok.isEnabled()
    dialog.memo.clear()
    dialog.folder.setText("勇者")
    dialog.show()
    left, right = dialog.reason.mapTo(dialog, QPoint(0, 0)), dialog.ok.mapTo(dialog, QPoint(0, 0))
    assert left.x()+dialog.reason.width() <= right.x()
    assert left.y() <= right.y()+dialog.ok.height() and right.y() <= left.y()+dialog.reason.height()
    red = theme.color("refusal")
    assert red.red() > 180 and max(red.green(), red.blue()) < 110


def test_create_keeps_name_and_memo(win, monkeypatch):
    def accept(dialog):
        dialog.name.setText(" 勇者 ")
        dialog.memo.setPlainText("主人公\n二行目")
        dialog.folder.setText("Hero")
        return 1

    monkeypatch.setattr(QDialog, "exec", accept)
    catalog.create(win)
    saved = data(win.storage.root, "Hero")
    assert (saved["name"], saved["memo"]) == ("勇者", "主人公\n二行目")
    assert list(saved)[:4] == ["type", "formatVersion", "name", "memo"]


def test_edit_later(win, monkeypatch):
    seen = []

    def change(name, memo):
        def accept(dialog):
            seen.append((dialog.name.text(), dialog.memo.toPlainText()))
            dialog.name.setText("")
            assert not dialog.ok.isEnabled() and "名前を入力" in dialog.reason.text()
            dialog.name.setText(name)
            dialog.memo.setPlainText(memo)
            assert dialog.ok.isEnabled()
            return 1
        monkeypatch.setattr(QDialog, "exec", accept)
        win.management.execute("名前と説明")

    before = data(win.storage.root)
    assert "name" not in before
    change("大木", "<b>森</b>の目印")
    assert seen == [("Tree", "")] and win.session.dirty and data(win.storage.root) == before
    assert "大木" in win.tabs.tabToolTip(0) and "&lt;b&gt;" in win.tabs.tabToolTip(0)
    assert win.save()
    assert data(win.storage.root) == before | dict(name="大木", memo="<b>森</b>の目印")
    change("大木", "<b>森</b>の目印")
    assert not win.session.dirty
    change("大木", "")
    assert win.session.dirty and win.save() and "memo" not in data(win.storage.root)
    win.session.history()
    assert win.session.doc.definition["memo"] == "<b>森</b>の目印"
    assert win.save() and data(win.storage.root)["memo"] == "<b>森</b>の目印"


def test_name_of_the_selected_tab(win):
    """選択中のタブの名前だけを示し、なければフォルダ名を示す。切り替え、変更、取り消し、閉じる操作に従う。"""
    long = "とても長い名前のスプライト"*5
    for target, values in (("Hero", dict(name="勇者", memo="主人公")), ("Long", dict(name=long))):
        apply(win.storage, target, ops(dict(type="CreateSprite", **values)), {}, create=True, owned=True)
    label = win.sprite_name
    assert not label.isHidden() and label.text() == "Tree"  # 名前のないデータ
    assert message(label) == "Tree\n"+NAME_BUTTON
    assert win.load("Hero") and not label.isHidden()
    assert label.text() == "勇者" and message(label) == "勇者\n主人公\n"+NAME_BUTTON
    assert win.load("Long") and label.text().endswith("…") and message(label) == long+"\n"+NAME_BUTTON
    win.tabs.setCurrentIndex(1)
    assert label.text() == "勇者" and win.tabs.tabText(1) == "Hero"
    win.operate(dict(type="SetDescription", name="魔王"))
    assert label.text() == "魔王"
    win.undo()
    assert label.text() == "勇者"
    win.operate(dict(type="SetDescription", name="剣&盾"))
    assert label.text() == "剣&&盾" and message(label).startswith("剣&盾\n")
    win.undo()
    win.tabs.setCurrentIndex(0)
    assert not label.isHidden() and label.text() == "Tree"
    for _ in range(3):
        win.close_tab(0)
    assert win.session is None and label.isHidden()


def test_edit_menu_opens_the_dialog(win, monkeypatch):
    seen = []
    monkeypatch.setattr(QDialog, "exec", lambda d: seen.append((d.windowTitle(), [b.text() for b in d.findChildren(QPushButton)])) or 0)
    menu = next(a.menu() for a in win.menuBar().actions() if a.text() == "編集")
    next(a for a in menu.actions() if a.text() == "名前と説明").trigger()
    assert seen[0][0] == "名前と説明" and seen[0][1][0] == "決定" and len(seen[0][1]) == 2


def test_name_without_name_in_a_folder(win):
    """分類フォルダの中でも、最後のフォルダ名だけを示す。"""
    shutil.copytree(REF/"Tree", win.storage.root/"Trees"/"Tree")
    assert win.load("Trees/Tree") and win.tabs.tabText(1) == "Trees/Tree" and win.sprite_name.text() == "Tree"


def test_name_button_opens_the_dialog(win, monkeypatch):
    def accept(dialog):
        assert dialog.windowTitle() == "名前と説明" and dialog.name.text() == "Tree"
        dialog.name.setText("大木")
        return 1

    monkeypatch.setattr(QDialog, "exec", accept)
    win.sprite_name.click()
    assert win.sprite_name.text() == "大木" and win.session.dirty
    win.undo()                                              # 未保存のままだと、閉じるときの確認で止まる
    assert win.sprite_name.text() == "Tree" and not win.session.dirty


def test_catalog_shows_the_name(win, monkeypatch):
    apply(win.storage, "Hero", ops(dict(type="CreateSprite", name="勇者", memo="主人公")), {}, create=True, owned=True)
    rows = []

    def look(dialog):
        from PySide6.QtWidgets import QLineEdit, QTreeWidget
        tree, search = dialog.findChild(QTreeWidget), dialog.findChild(QLineEdit)
        search.setText("勇者")
        rows.extend((tree.topLevelItem(i).text(0), tree.topLevelItem(i).text(2), tree.topLevelItem(i).toolTip(2))
                    for i in range(tree.topLevelItemCount()) if not tree.topLevelItem(i).isHidden())
        return 0

    monkeypatch.setattr(QDialog, "exec", look)
    catalog.choose(win)
    assert [row[:2] for row in rows] == [("Hero", "勇者")] and "主人公" in rows[0][2]


@pytest.mark.parametrize("kind", ["composite", "particle"])
def test_commands(root, kind):
    cli(root, "create", "Fire", "--type", kind, "--name", "たき火", "--memo", "明かり")
    info = cli(root, "info", "Fire", "--full")
    assert (info["name"], info["displayName"], info["memo"]) == ("Fire", "たき火", "明かり")
    items = {i["path"]: i for i in cli(root, "list")["items"]}
    assert items["Fire"]["displayName"] == "たき火" and "memo" not in items["Fire"] and "displayName" not in items["Tree"]
    store = Storage(root)
    apply(store, "Fire", ops(dict(type="SetDescription", memo="")), {})
    assert data(root, "Fire")["name"] == "たき火" and "memo" not in data(root, "Fire")
    apply(store, "Fire", ops(dict(type="RenameSprite", newName="Flame")), {"confirm": True})
    assert data(root, "Flame")["name"] == "たき火"
    cli(root, "create", "Plain", "--type", kind)
    assert data(root, "Plain")["name"] == "Plain"
    for bad in (dict(), dict(name=""), dict(name="a\nb"), dict(name="あ"*101), dict(memo="あ"*1001)):
        with pytest.raises(Problem):
            apply(store, "Flame", ops(dict(type="SetDescription", **bad)), {})
