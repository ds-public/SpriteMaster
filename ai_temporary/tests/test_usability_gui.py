"""取り込み、ドロップ、エラー表示、プロジェクトの記録、ヘルプを確認する。"""

import json
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6.QtCore import QMimeData, QSettings, QUrl
from PySide6.QtWidgets import QDialog
import pytest

from sprite_master.adapters.storage import Storage
from sprite_master.gui import dialogs, help as help_module, importing, start
from sprite_master.gui.importing import ImportDialog, dropped, fit, free_name, import_files, receive
from test_p2 import work
from test_p3_gui import window


@pytest.fixture
def pictures(tmp_path):
    paths = []
    for name, size, color in (("赤い 絵", (10, 9), (255, 0, 0, 255)), ("Blue", (16, 8), (0, 0, 255, 255)),
                              ("dot", (8, 8), (0, 255, 0, 255))):
        paths.append(tmp_path/f"{name}.png")
        Image.new("RGBA", size, color).save(paths[-1])
    return paths


def mime(*paths):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
    return data


def test_names_and_sizes():
    assert free_name("赤い 絵", []) == "Image"
    assert free_name("my icon", []) == "my_icon"
    assert free_name("dot", ["Dot", "dot_2"]) == "dot_3"
    assert [fit(n, "Pad") for n in (1, 8, 9)] == [8, 8, 16]
    assert [fit(n, "Crop") for n in (1, 8, 15)] == [8, 8, 8]


def test_dialog_checks(qtbot, pictures):
    dialog = ImportDialog(None, pictures[0], (10, 9), ["Dot"])
    qtbot.addWidget(dialog)
    assert dialog.operation()["width"] == 16 and dialog.operation()["height"] == 16
    assert "align" in dialog.operation() and "filter" not in dialog.operation()
    dialog.mode.setCurrentIndex(2)
    assert "align" not in dialog.operation() and dialog.operation()["filter"] == "Nearest"
    dialog.name.setText("dot")
    assert not dialog.ok.isEnabled() and "同じ名前" in dialog.reason.text()
    dialog.name.setText("New")
    dialog.width_.setValue(17)
    assert not dialog.ok.isEnabled() and "8 の倍数" in dialog.reason.text()
    dialog.width_.setValue(24)
    assert dialog.ok.isEnabled()


def test_import_is_one_step(work, qtbot, monkeypatch, pictures):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        before = set(win.session.doc.images)
        shown = []

        def accept(dialog):
            shown.append(dialog)
            dialog.same.setChecked(True)
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(ImportDialog, "exec", accept)
        assert import_files(win, pictures)
        # 2 枚目以降は同じ設定を使い、既存の Dot と衝突する名前を避ける
        assert len(shown) == 1
        images = win.session.doc.images
        assert set(images)-before == {"Image", "Blue", "dot_2"}
        assert images["Image"].shape[:2] == (16, 16) and images["Blue"].shape[:2] == (8, 16)
        assert np.count_nonzero(images["Image"][:, :, 3]) == 90
        assert win.session.image == "dot_2"
        win.undo()
        assert set(win.session.doc.images) == before
        # 途中で取り消したときは 1 枚も残さない
        answers = iter([True, False])
        monkeypatch.setattr(ImportDialog, "exec", lambda _: next(answers))
        assert not import_files(win, pictures[:2])
        assert set(win.session.doc.images) == before and not win.session.dirty


def test_menu_import(work, qtbot, monkeypatch, pictures):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        monkeypatch.setattr(dialogs, "open_files", lambda *a: [str(pictures[1])])
        monkeypatch.setattr(ImportDialog, "exec", lambda _: True)
        win.image_action("ImportImage")
        assert "Blue" in win.session.doc.images


def test_drop(work, qtbot, monkeypatch, pictures, tmp_path):
    assert dropped(mime(*pictures)) and not dropped(mime(pictures[0], work)) and not dropped(QMimeData())
    assert dropped(mime(work/"Tree")) and not dropped(mime(work/"Tree", work/"Mini"))
    note = tmp_path/"note.txt"
    note.write_text("x")
    assert not dropped(mime(note))
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        receive(win, [work/"Tree"])
        assert win.session.doc.target == "Tree"
        receive(win, [work/"Other/Pair/Pair.json"])
        assert win.session.doc.target == "Other/Pair"
        for outside in (tmp_path, work):
            receive(win, [outside])
            assert "プロジェクトフォルダ" in win.statusBar().currentMessage()
        calls = []
        monkeypatch.setattr(importing, "import_files", lambda _, paths: calls.append(paths))
        receive(win, pictures)
        assert calls == [pictures]


def test_errors_stay(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        bar = win.statusBar()
        win.load("None")
        error = bar.currentMessage()
        assert error and bar.styleSheet() and bar.errors[-1][1] == error
        win.canvas.cursor_info.emit("0, 0")
        win.refresh()
        assert bar.currentMessage() == error
        bar.timer.timeout.emit()
        win.canvas.cursor_info.emit("0, 0")
        assert bar.currentMessage() == "0, 0" and not bar.styleSheet()
        bar.fail("失敗")
        bar.showMessage("保存しました")
        assert bar.currentMessage() == "保存しました" and not bar.styleSheet()


def test_recent_roots(tmp_path, qtbot):
    store = QSettings(str(tmp_path/"s.ini"), QSettings.Format.IniFormat)
    for broken in ("{", '{"a":1}', "[1]"):
        store.setValue(start.KEY, broken)
        assert start.recent_roots(store) == []
    first, second = tmp_path/"一", tmp_path/"二"
    first.mkdir()
    second.mkdir()
    for path in (first, second, first):
        start.remember_root(path, store)
    assert start.recent_roots(store) == [str(first), str(second)]
    first.rmdir()
    (second/".SpriteMaster").mkdir()
    assert start.existing_roots(store) == [str(second)] == start.recent_roots(store)
    dialog = start.RootDialog(start.recent_roots(store))
    qtbot.addWidget(dialog)
    assert dialog.path == str(second) and dialog.open_button.isEnabled()
    for i in range(20):
        start.remember_root(tmp_path/str(i), store)
    assert len(json.loads(store.value(start.KEY))) == start.LIMIT


def test_recent_menu(work, qtbot, monkeypatch, tmp_path):
    from sprite_master.gui import management

    with Storage(work).editor() as store:
        win = window(store, qtbot)
        other = tmp_path/"別のルート"
        other.mkdir()
        gone = next(f"{c}:\\none" for c in "QWXYZ" if not Path(f"{c}:\\").exists())
        monkeypatch.setattr(management, "existing_roots", lambda: [str(work), str(other), gone])
        win.management.fill_roots()
        rows = win.management.roots.actions()
        assert [row.text() for row in rows] == [str(other), gone]
        assert [row.isEnabled() for row in rows] == [True, False]
        monkeypatch.setattr(win, "close", lambda: True)
        rows[0].trigger()
        assert win.next_root == str(other)


def test_help(work, qtbot, monkeypatch):
    opened = []
    monkeypatch.setattr(help_module.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        for label, name in help_module.PAGES.items():
            win.management.run(label)
            assert opened[-1] == (help_module.ROOT/name).as_posix()
        monkeypatch.setattr(help_module.QDesktopServices, "openUrl", lambda url: False)
        win.management.run("マニュアル")
        assert "マニュアルを開けません" in win.statusBar().currentMessage()
        monkeypatch.setattr(help_module.About, "exec", lambda dialog: opened.append(dialog))
        win.management.run("このソフトウェアについて")
        assert isinstance(opened[-1], help_module.About)


def test_license(qtbot):
    dialog = help_module.License(None)
    qtbot.addWidget(dialog)
    texts = [dialog.tabs.widget(i).toPlainText() for i in range(dialog.tabs.count())]
    assert "Permission is hereby granted" in texts[1]
    assert all("Copyright (c) 2026 DS-Works" in text for text in texts)


def test_menu_order(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        menus = {entry.text(): entry.menu() for entry in win.menuBar().actions()}
        files = menus["ファイル"].actions()
        assert files[-1].text() == "終了" and files[-2].isSeparator()
        assert [action.text() for action in files].count("終了") == 1
        names = [None if action.isSeparator() else action.text() for action in menus["ヘルプ"].actions()]
        assert names == ["このソフトウェアについて", None, "マニュアル", "リリースノート", None,
                         "操作一覧", "ショートカット一覧", "診断の見方", "エラーの履歴", "仕様書"]
