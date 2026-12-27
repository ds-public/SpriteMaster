"""パレットの ID と、画面に示すパレット名を確認する。"""

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QInputDialog, QPushButton

from sprite_master.adapters.storage import Storage
from sprite_master.application.editing import apply
from sprite_master.core.model import Problem
from sprite_master.core.palettes import titles
from sprite_master.gui.palette import InfoDialog
from sprite_master.gui.project_settings import SettingsDialog
from test_p2 import ops, work
from test_p3 import cli
from test_p3_gui import window


def make(key, name=None):
    return dict(type="CreatePalette", palette=key, maxColors=4) | ({} if name is None else dict(name=name))


def saved(root, key):
    return json.loads((root/f"Palettes/{key}.json").read_text("utf8"))


@pytest.fixture
def win(work, qtbot, monkeypatch):
    apply(Storage(work), ".", ops(make("BW", "白黒"), make("Old-Style")), {})
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show_palettes()
        monkeypatch.setattr(win, "may_close", lambda *a: True)      # 未保存のまま終えても、保存を尋ねない
        yield win


def fill(monkeypatch, key, name, seen=None):
    def run(dialog):
        if seen is not None:
            seen.append((dialog.key.text(), dialog.name.text()))
        dialog.key.setText(key)
        dialog.name.setText(name)
        assert dialog.ok.isEnabled(), dialog.reason.text()
        return 1
    monkeypatch.setattr(InfoDialog, "exec", run)


def shown(dialog):
    return [(dialog.names.item(i).text(), dialog.names.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(dialog.names.count())]


def test_only_valid_ids_are_accepted(win, qtbot):
    dialog = InfoDialog(win.palette_window, win.project)
    qtbot.addWidget(dialog)
    assert [b.text() for b in dialog.findChildren(QPushButton)] == ["決定", "キャンセル"]
    assert "省略できます" in dialog.note.text()
    for key, expected in (("", "入力して"), (" ", "使えない文字"), ("My Palette", "使えない文字"), ("Hero ", "使えない文字"),
                          ("主人公", "使えない文字"), ("Ｈｅｒｏ", "使えない文字"), ("A-B", "使えない文字"), ("a/b", "使えない文字"),
                          ("bw", "同じ ID"), ("CON", "予約"), ("Hero_16", "")):
        dialog.key.setText(key)
        assert expected in dialog.reason.text() and bool(expected) == bool(dialog.reason.text()), key
        assert dialog.ok.isEnabled() == (not expected), key
    dialog.name.setText("主人公 用")
    assert dialog.ok.isEnabled() and dialog.values() == ("Hero_16", "主人公 用")
    dialog.name.setText("a\tb")
    assert not dialog.ok.isEnabled() and "使えない文字" in dialog.note.text()


def test_deleted_id_is_refused_until_saved(win, qtbot):
    assert win.project.execute([dict(type="DeletePalette", palette="BW")], lambda _: True)
    dialog = InfoDialog(win.palette_window, win.project)
    qtbot.addWidget(dialog)
    dialog.key.setText("BW")
    assert "先にプロジェクトを保存" in dialog.reason.text() and not dialog.ok.isEnabled()


def test_names_are_shown_instead_of_ids(win, monkeypatch, qtbot):
    dialog = win.palette_window
    assert shown(dialog) == [("Old-Style", "Old-Style"), ("白黒", "BW")]
    fill(monkeypatch, "Hero", "主人公")
    dialog.change("CreatePalette")
    assert ("主人公", "Hero") in shown(dialog) and dialog.selected == "Hero" and not dialog.report.text()
    assert dialog.names.currentItem().text() == "主人公" and "Hero" in dialog.names.currentItem().toolTip()
    texts = {win.binding.itemData(i): win.binding.itemText(i) for i in range(win.binding.count())}
    assert texts["Hero"].startswith("主人公 ") and texts["Old-Style"].startswith("Old-Style ")
    win.choose_palette("Hero")
    assert win.session.doc.binding["name"] == "Hero" and win.binding.currentText().startswith("主人公 ")
    settings = SettingsDialog(win, {})
    qtbot.addWidget(settings)
    from PySide6.QtWidgets import QComboBox
    rows = [{box.itemData(i): box.itemText(i) for i in range(box.count())} for box in settings.findChildren(QComboBox)]
    assert any(row.get("Hero") == "主人公" for row in rows)
    offered = []
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a: (offered.append(a[3]) or "白黒" if "白黒" in a[3] else a[3][0], True))
    win.image_action("SetPaletteBinding")
    assert offered[0] == ["Old-Style", "主人公", "白黒"] and win.session.doc.binding["name"] == "BW"


def test_rename(win, monkeypatch, work):
    dialog, seen = win.palette_window, []
    monkeypatch.setattr(dialog, "agree", lambda paths: True)
    dialog.reload("BW")
    fill(monkeypatch, "BW", "", seen)
    dialog.change("RenamePalette")
    assert seen == [("BW", "白黒")] and win.project.dirty and "改名を保存" not in dialog.report.text()
    assert saved(work, "BW")["name"] == "白黒" and dialog.names.currentItem().text() == "BW"
    dialog.change("undo")
    assert not win.project.dirty and dialog.names.currentItem().text() == "白黒"
    fill(monkeypatch, "Mono", "単色")
    dialog.change("RenamePalette")
    assert saved(work, "Mono")["name"] == "単色" and not (work/"Palettes/BW.json").exists()
    dialog.change("undo")
    assert saved(work, "BW")["name"] == "白黒" and ("白黒", "BW") in shown(dialog)
    dialog.reload("Old-Style")
    fill(monkeypatch, "Old-Style", "昔")
    dialog.change("RenamePalette")
    assert ("昔", "Old-Style") in shown(dialog)
    assert win.save_project() and saved(work, "Old-Style")["name"] == "昔"


def test_import_starts_from_the_file(win, monkeypatch, work):
    from sprite_master.gui import dialogs
    path = work/"Sky_4.json"
    path.write_text(json.dumps(dict(type="Palette", formatVersion=2, name="空", maxColors=4, colors=[])), "utf8")
    monkeypatch.setattr(dialogs, "open_file", lambda *a: str(path))
    seen = []
    fill(monkeypatch, "Sky", "青空", seen)
    win.palette_window.change("ImportPalette")
    assert seen == [("Sky_4", "空")] and win.project.current["Sky"]["name"] == "青空"
    monkeypatch.setattr(InfoDialog, "exec", lambda dialog: 0)
    before = win.project.current
    win.palette_window.change("DuplicatePalette")
    assert win.project.current == before


def test_same_names_are_told_apart():
    assert titles(dict(B=dict(name="空"), A=dict(name="空"), C={})) == dict(C="C", A="空（A）", B="空（B）")


def test_commands(work):
    store = Storage(work)
    apply(store, ".", ops(make("Hero", " 主人公 "), make("Plain")), {})
    answer = cli(work, "palette")
    assert answer == dict(palettes=["Hero", "Plain"], names=dict(Hero="主人公"))
    before = cli(work, "palette", "Hero")
    apply(store, ".", ops(dict(type="SetPaletteName", palette="Hero", name="")), {})
    after = cli(work, "palette", "Hero")
    assert "name" not in after["palette"] and before["paletteHash"] == after["paletteHash"]
    apply(store, ".", ops(dict(type="DuplicatePalette", palette="Hero", newName="Two", name="二"),
                          dict(type="SetPaletteName", palette="Hero", name="一")), {})
    apply(store, ".", ops(dict(type="RenamePalette", palette="Hero", newName="One")), {})
    assert cli(work, "palette")["names"] == dict(One="一", Two="二")
    for bad in (dict(palette="One"), dict(palette="None", name="a"), dict(palette="One", name="a\nb"), dict(palette="One", name="あ"*101)):
        with pytest.raises(Problem):
            apply(store, ".", ops(dict(type="SetPaletteName", **bad)), {})
