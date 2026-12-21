"""前回開いていたタブの復元を確認する。"""

import json
import shutil

from sprite_master.adapters.relocation import redirect
from sprite_master.adapters.storage import Storage
from sprite_master.gui.window import Window
from test_p2 import work


def start(work, qtbot, check):
    with Storage(work).editor() as store:
        win = Window(store)
        qtbot.addWidget(win)
        win.management.restore_tabs()
        check(win)
        win.close()
    return json.loads((work/".SpriteMaster/Settings.json").read_bytes())


def names(win):
    return [s.base.target for s in win.sessions], win.session and win.session.base.target


def test_restores_tabs_and_active(work, qtbot):
    def first(win):
        assert names(win) == ([], None)
        assert win.load("Mini") and win.load("Other/Pair")
        win.tabs.setCurrentIndex(0)

    saved = start(work, qtbot, first)
    assert saved["openTabs"] == ["Mini", "Other/Pair"] and saved["activeTab"] == "Mini"

    def second(win):
        assert names(win) == (["Mini", "Other/Pair"], "Mini")
        assert win.tabs.currentIndex() == 0 and win.preview.session is win.session
        assert not win.statusBar().errors
        win.close_tab(0)

    again = start(work, qtbot, second)
    # 復元しただけでは「最近開いた項目」の並びを変えない
    assert again["recent"] == saved["recent"]
    assert again["openTabs"] == ["Other/Pair"] and again["activeTab"] == "Other/Pair"

    def third(win):
        assert names(win) == (["Other/Pair"], "Other/Pair")
        win.close_tab(0)

    assert start(work, qtbot, third)["openTabs"] == []
    start(work, qtbot, lambda win: names(win) == ([], None) or 1/0)


def test_skips_missing_and_broken(work, qtbot):
    start(work, qtbot, lambda win: (win.load("Mini"), win.load("Other/Pair")))
    shutil.rmtree(work/"Other/Pair")

    def check(win):
        assert names(win) == (["Mini"], "Mini")
        assert "Other/Pair" in win.statusBar().currentMessage()

    start(work, qtbot, check)
    path = work/".SpriteMaster/Settings.json"
    for value in ("Mini", [1, None], {}):
        path.write_text(json.dumps(dict(openTabs=value, activeTab=3)), encoding="utf-8")
        start(work, qtbot, lambda win: names(win) == ([], None) or 1/0)


def test_rename_follows():
    raw = json.dumps(dict(openTabs=["A", "B"], activeTab="A")).encode()
    obj = json.loads(redirect({"@settings": raw}, "A", "C")["@settings"])
    assert obj == dict(openTabs=["C", "B"], activeTab="C")
