"""「プロジェクトを保存」が、全タブとプロジェクトを保存することを確認する。"""

from PySide6.QtWidgets import QMessageBox

from sprite_master.adapters.storage import Storage
from test_p2 import work
from test_p3_gui import window

FRESH = dict(type="CreatePalette", palette="Fresh", maxColors=16, colors=[])


def prepare(win):
    """2 つのタブ、共通パレット、プロジェクト設定を未保存にする。"""
    win.load("Tree")
    for index in (0, 1):
        win.tabs.setCurrentIndex(index)
        assert win.operate(dict(type="AddElement", element=dict(id="Extra")))
    win.project.load()
    win.project.execute([FRESH], lambda _: True)
    win.project.change_settings(dict(preview=dict(width=640, height=360)))
    win.tabs.setCurrentIndex(0)
    win.refresh()


def test_everything_is_saved(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        prepare(win)
        assert all(tab.dirty for tab in win.sessions) and win.project.dirty and win.project.settings_dirty
        action = next(a for a in win.menuBar().actions()[0].menu().actions() if a.text() == "プロジェクトを保存")
        assert action.isEnabled()
        action.trigger()
        assert not any(tab.dirty for tab in win.sessions) and not win.project.dirty
        assert win.tabs.currentIndex() == 0 and "タブ 2 件" in win.statusBar().currentMessage()
        assert all("Extra" in store.read(name).nodes for name in ("Mini", "Tree"))
        assert "Fresh" in store.palettes() and store.project()["preview"]["width"] == 640
        assert not action.isEnabled()


def test_project_only(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.close_tab(0)
        win.project.load()
        win.project.execute([FRESH], lambda _: True)
        assert win.management.save_all() and "Fresh" in store.palettes()


def test_stops_at_failure(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        prepare(win)
        monkeypatch.setattr(QMessageBox, "warning", lambda *_: None)
        import sprite_master.gui.window as module
        real = module.save_session

        def fail(storage, tab, backup):
            if tab.base.target == "Tree":
                raise OSError("書き込めません")
            return real(storage, tab, backup)
        monkeypatch.setattr(module, "save_session", fail)
        assert not win.management.save_all()
        assert win.session.base.target == "Tree" and win.session.dirty
        assert not win.sessions[0].dirty and not win.project.dirty


def test_enabled_only_with_changes(work, qtbot):
    """現在のタブ、裏のタブ、共通パレットのどれかに変更があるときだけ押せる。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.load("Tree")
        action = win.management.save_everything
        assert not action.isEnabled()
        win.operate(dict(type="AddElement", element=dict(id="Extra")))
        assert action.isEnabled()
        win.tabs.setCurrentIndex(0)
        assert not win.session.dirty and action.isEnabled()
        win.tabs.setCurrentIndex(1)
        win.undo()
        assert not action.isEnabled()
        win.project.load()
        win.project.execute([FRESH], lambda _: True)
        win.refresh()
        assert action.isEnabled() and not any(tab.dirty for tab in win.sessions)
        win.save_project()
        assert not action.isEnabled()
        win.close_tab(1)
        win.close_tab(0)
        assert not action.isEnabled()
