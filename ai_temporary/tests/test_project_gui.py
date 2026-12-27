"""プロジェクトの切り替えと、共通パレット・設定の手動保存を確認する。"""

import json

from PySide6.QtWidgets import QMessageBox
import pytest

from sprite_master.adapters import work as ai
from sprite_master.adapters.storage import Storage
from sprite_master.application.shared import PROJECT
from sprite_master.core.model import Problem
from sprite_master.gui import management, project_settings
from sprite_master.gui.window import Window
from test_p2 import work
from test_p3 import BIND, CREATE
from test_p3_gui import leave, window

RED = "#FFFF0000"
SET = dict(type="SetPaletteColor", palette="BW", name="a", color=RED)


def bare(store, qtbot):
    """複合スプライトを開いていないウィンドウ。"""
    win = Window(store)
    qtbot.addWidget(win, before_close_func=leave)
    return win


def yes(_):
    return True


def answers(monkeypatch, *values):
    asked, values = [], list(values)

    def question(parent, title, text, *args, **kwargs):
        asked.append(text)
        return values.pop(0)

    monkeypatch.setattr(QMessageBox, "question", question)
    return asked


def create(win):
    """登録色の名前を問わず使えるよう、最初の色だけを a という名前にする。"""
    colors = [dict(CREATE["colors"][0], name="a"), *CREATE["colors"][1:]]
    assert win.project.execute([dict(CREATE, colors=colors)], yes)
    win.refresh()


def test_menu(work, qtbot, monkeypatch, tmp_path):
    with Storage(work).editor() as store:
        win = bare(store, qtbot)
        menu = win.menuBar().actions()[0].menu()
        names = [action.text() for action in menu.actions()]
        at = names.index("プロジェクトを開く…")
        assert names[at:at+2] == ["プロジェクトを開く…", "最近開いたプロジェクト"]
        assert "プロジェクトを保存" in names and "プロジェクトの保存" not in names
        everything = [a.text() for m in win.menuBar().actions() for a in m.menu().actions()]
        assert "プロジェクト設定" in everything and not any("制作ルート" in name for name in everything)
        opened = []
        monkeypatch.setattr(win.management, "change_root", lambda *a: opened.append(a))
        for answer in (None, (str(tmp_path), None), (str(tmp_path), dict(name="新作"))):
            monkeypatch.setattr(management, "choose_root", lambda parent, found=answer: found)
            menu.actions()[at].trigger()
        assert opened == [(str(tmp_path), None), (str(tmp_path), dict(name="新作"))]


def test_save_without_sprite(work, qtbot):
    with Storage(work).editor() as store:
        win = bare(store, qtbot)
        action = win.management.save_everything
        assert win.session is None and not action.isEnabled()
        win.show_palettes()
        dialog = win.palette_window
        assert not dialog.save.isEnabled()
        create(win)
        assert action.isEnabled() and dialog.save.isEnabled() and dialog.windowTitle().endswith("*")
        assert not store.palettes()
        action.trigger()
        assert list(store.palettes()) == ["BW"]
        assert not action.isEnabled() and not dialog.save.isEnabled() and not dialog.windowTitle().endswith("*")
        # 保存後の変更を元に戻すと、保存済みの内容に対する変更になる
        dialog.reload("BW")
        assert win.project.execute([SET], yes)
        dialog.change("undo")
        assert not action.isEnabled()
        dialog.change("redo")
        assert action.isEnabled() and store.palettes()["BW"]["colors"][1]["color"] != RED
        dialog.save.click()
        assert store.palettes()["BW"]["colors"][1]["color"] == RED


def test_settings(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        monkeypatch.setattr(project_settings, "project_settings", lambda *a: dict(limits=dict(maxAtlasDimension=1024)))
        win.management.run("プロジェクト設定")
        assert win.management.save_everything.isEnabled() and not (work/f"{work.name}.sm.json").exists()
        assert win.session.doc.project["limits"]["maxAtlasDimension"] == 1024 and not win.session.dirty
        # 開いている画像が収まらない上限は受け付けない
        with pytest.raises(Problem):
            win.project.change_settings(dict(limits=dict(maxImageWidth=1)))
        assert win.save_project()
        assert json.loads((work/f"{work.name}.sm.json").read_bytes())["limits"]["maxAtlasDimension"] == 1024
        # 照合値も更新され、続けて複合スプライトを保存できる
        win.operate(dict(type="AddElement", element=dict(id="Later")))
        assert win.save()


def test_sprite_saves_project(work, qtbot):
    """使っているパレットが未保存なら、参照だけが先に保存されないよう一緒に保存する。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        create(win)
        win.operate(dict(type="AddElement", element=dict(id="Free")))
        assert win.save() and win.project.dirty and not store.palettes()
        win.operate(BIND)
        assert win.save() and not win.project.dirty
        assert PROJECT in win.statusBar().currentMessage()
        assert store.read("Mini").binding["name"] == "BW" and not store.read("Mini").readonly
        # ほかのタブを後から開いても、未保存の色が見える
        win.project.execute([SET], yes)
        win.load("Pair")
        assert win.session.doc.palettes["BW"]["colors"][1]["color"] == RED


def test_delete_and_rename(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        create(win)
        win.operate(BIND)
        assert win.save()
        win.sessions.clear()
        # 閉じた複合スプライトの参照も調べる
        with pytest.raises(Problem, match="Mini/Editor.json"):
            win.project.execute([dict(type="DeletePalette", palette="BW")], yes)
        win.project.execute([SET], yes)
        asked = []
        rename = [dict(type="RenamePalette", palette="BW", newName="Mono")]
        assert not win.project.execute(rename, lambda paths: asked.extend(paths))
        assert asked == [PROJECT] and win.project.dirty
        assert win.project.execute(rename, yes) and not win.project.dirty
        assert store.palettes()["Mono"]["colors"][1]["color"] == RED
        assert store.read("Mini").binding["name"] == "Mono"
        win.project.execute([dict(type="DuplicatePalette", palette="Mono", newName="Copy")], yes)
        win.save_project()
        assert win.project.execute([dict(type="DeletePalette", palette="Copy")], yes)
        assert "Copy" in store.palettes()
        with pytest.raises(Problem, match="先にプロジェクトを保存"):
            win.project.execute([dict(type="DuplicatePalette", palette="Mono", newName="COPY")], yes)
        assert win.save_project() and list(store.palettes()) == ["Mono"]


def test_close(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = bare(store, qtbot)
        create(win)
        win.management.tick()
        assert store.draft()
        buttons = QMessageBox.StandardButton
        asked = answers(monkeypatch, buttons.Cancel, buttons.Discard)
        assert not win.close() and win.project.dirty and store.draft()
        assert win.close() and len(asked) == 2 and PROJECT in asked[0]
        assert not store.palettes() and store.draft() is None


def test_recover(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        create(win)
        win.project.change_settings(dict(preview=dict(width=64)))
        win.management.tick()
    # 保存せずに異常終了した後の起動
    with Storage(work).editor() as store:
        again = bare(store, qtbot)
        shown = []
        monkeypatch.setattr(management, "choose", lambda *a, **k: shown.append(a[3]) or None)
        again.management.recover_project()
        # 読み込まなければ、次に保存するまで残す
        again.management.tick()
        assert PROJECT in shown[0] and not again.project.dirty and store.draft()
        monkeypatch.setattr(management, "choose", lambda *a, **k: 0)
        again.management.recover_project()
        assert again.project.dirty and again.project.current.keys() == {"BW"}
        assert again.project.project["preview"]["width"] == 64
        assert again.save_project() and store.draft() is None
        assert list(store.palettes()) == ["BW"] and store.project()["preview"]["width"] == 64


def test_interval(work, qtbot, monkeypatch):
    """間隔は「ファイル」で選ぶ。既定は 10 分。無しなら、残さず、開いた直後にも尋ねない。"""
    def texts(menu, checked=False):
        return [a.text() for a in menu.actions() if a.isChecked() or not checked]

    with Storage(work).editor() as store:
        win = window(store, qtbot)
        create(win)
        files, timer = win.menuBar().actions()[0].menu(), win.management.timer
        entries = files.actions()
        at = next(i for i, a in enumerate(entries) if a.text() == "バックアップ間隔")
        menu = entries[at].menu()
        assert entries[at+1].text() == "バックアップ作成" and texts(files).count("バックアップ間隔") == 1
        assert texts(menu) == ["無し", "5 分", "10 分", "30 分", "60 分"] and texts(menu, True) == ["10 分"]
        assert timer.isActive() and timer.interval() == 600000
        for action, minutes in zip(menu.actions()[1:], (5, 10, 30, 60)):
            action.trigger()
            assert timer.isActive() and timer.interval() == minutes*60000
        win.management.tick()
        menu.actions()[0].trigger()
        assert not timer.isActive() and texts(menu, True) == ["無し"]
    # 保存せずに異常終了した後の起動。選んだ間隔を引き継ぐ
    with Storage(work).editor() as store:
        again = bare(store, qtbot)
        shown = []
        monkeypatch.setattr(management, "choose", lambda *a, **k: shown.append(a) or None)
        assert store.draft() and not again.management.timer.isActive()
        again.management.recover_project()
        assert not shown and store.draft()
        again.management.set_interval(30)
        again.management.recover_project()
        assert len(shown) == 1 and again.management.timer.interval() == 1800000
        # 選択肢にない値は、既定とみなす
        again.management.remember(autoMinutes=7)
        assert again.management.interval() == 10


def test_external_change(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        create(win)
        assert win.save_project()
        win.project.execute([SET], yes)
        path = work/"Palettes/BW.json"
        path.write_bytes(path.read_bytes().replace(b'"maxColors": 4', b'"maxColors": 16'))
        before = path.read_bytes()
        monkeypatch.setattr(management, "ask", lambda text, parent, options: "再読み込み")
        assert not win.save_project() and path.read_bytes() == before
        assert not win.project.dirty and win.project.current["BW"]["maxColors"] == 16


def test_ai_waits_for_project(work, qtbot):
    with Storage(work).editor() as store:
        win = bare(store, qtbot)
        create(win)
        shown = []
        win.work_lock.show_box = lambda box: shown.append(box.informativeText())
        win.work_lock.hand_over(ai.Work(ai.REQUESTED, "作業", 0, 0, "x"))
        assert PROJECT in shown[0] and not store.suspended
