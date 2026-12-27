"""AI の作業中の画面ロック（S05）。別プロセスの CLI と画面の間で編集権を受け渡す。"""

import json
import subprocess
import sys
import time
from dataclasses import replace

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer

from sprite_master.adapters import generations as gen, work as state
from sprite_master.adapters.locking import lock
from sprite_master.adapters.storage import Storage
from sprite_master.adapters.workspace import checked
from sprite_master.core.model import Problem
from sprite_master.gui import management
from test_p1 import ROOT, cli, operation, root
from test_p3_gui import window

LEFT = Qt.MouseButton.LeftButton


def ask(qtbot, root, *args, status=0):
    """画面の処理を続けながら、別プロセスのコマンドの終了を待つ。"""
    process = subprocess.Popen([sys.executable, "-P", "-m", "sprite_master", *args, "--json"], cwd=root,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    qtbot.waitUntil(lambda: process.poll() is not None, timeout=20000)
    out, err = process.communicate()
    assert process.returncode == status, (out, err)
    return checked(out, "CommandResult")


def begin(qtbot, root, text="歩く動きを作成中"):
    return ask(qtbot, root, "work", "begin", text)["data"]


def pixel(win):
    return win.session.doc.images["Dot"][2, 1].tolist()


def age(root, seconds):
    with lock(root, work=True):
        work = state._load(root)
        state._save(root, replace(work, updated=time.time()-seconds))


def test_cli_only(root):
    assert cli(root, "work", "status") == dict(state="idle", text="", screenOpen=False, elapsedSeconds=0)
    assert cli(root, "work", "end")["ended"] is False
    data = cli(root, "work", "begin", "一")
    assert (data["state"], data["text"], data["screenOpen"]) == ("active", "一", False)
    assert cli(root, "work", "begin", "二")["text"] == "二"
    cli(root, "apply", "Mini", "--input", "-", raw=operation())
    assert cli(root, "work", "end")["ended"] is True
    for args in ([], ["begin"], ["begin", " "], ["begin", "あ"*201], ["end", "余分"], ["other"]):
        cli(root, "work", *args, status=2)


def test_hand_over_and_back(root, qtbot):
    with Storage(root).editor() as store:
        win = window(store, qtbot)
        win.resize(1200, 800)
        win.show()
        win.load("Mini")
        win.canvas.zoom = win.session.edit_zoom = 24
        cli(root, "apply", "Mini", "--input", "-", raw=operation(), status=5)
        before = pixel(win)
        assert begin(qtbot, root)["screenOpen"] is True
        curtain = win.work_lock.curtain
        assert store.suspended and curtain.isVisible() and curtain.size() == win.size()
        assert curtain.text.text() == "歩く動きを作成中"
        # 画面のどこを操作しても変わらず、画面側からは書き込めない
        qtbot.mouseClick(win.canvas, LEFT, pos=QPoint(60, 60))
        qtbot.keyClick(win, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
        assert not win.session.dirty and not win.session.pending
        with pytest.raises(Problem, match="作業中"):
            with store.access(write=True, owned=True):
                pass
        settings = root/".SpriteMaster/Settings.json"
        saved = settings.read_bytes()
        win.management.remember(grid=False)
        win.management.tick()
        assert settings.read_bytes() == saved
        old = win.session
        cli(root, "apply", "Mini", "--input", "-", raw=operation())
        cli(root, "create", "New")
        assert ask(qtbot, root, "work", "end")["data"]["ended"] is True
        qtbot.waitUntil(lambda: not store.suspended, timeout=5000)
        assert not curtain.isVisible() and "Mini" in win.statusBar().currentMessage()
        assert win.session is not old and pixel(win) != before and not win.session.dirty
        assert win.canvas.zoom == 24 and json.loads(settings.read_bytes())["grid"] is False
        cli(root, "apply", "Mini", "--input", "-", raw=operation(), status=5)
        # 変更がなければ、タブも操作履歴もそのまま残す
        old = win.session
        begin(qtbot, root)
        ask(qtbot, root, "work", "end")
        qtbot.waitUntil(lambda: not store.suspended, timeout=5000)
        assert win.session is old
        win.close()


def press(win, text, shown):
    """AI の作業の開始の確認に、表示と同時に答える。"""
    def show(box):
        shown.append(box.text()+box.informativeText())
        box.open()
        QTimer.singleShot(0, next(b for b in box.buttons() if b.text() == text).click)
    win.work_lock.show_box = show


def test_unsaved_is_asked(root, qtbot):
    path, shown = root/"Mini/Mini.json", []
    with Storage(root).editor() as store:
        win = window(store, qtbot)
        win.load("Mini")
        before = path.read_bytes()
        win.operate(dict(type="SetGroupOpacity", enabled=True))
        win.management.tick()
        assert win.session.dirty and gen.newer(store).keys() == {"Mini"}
        press(win, "始めさせない", shown)
        answer = ask(qtbot, root, "work", "begin", "作業", status=5)
        assert answer["errors"][0]["code"] == "SESSION_LOCKED" and "取り消されました" in answer["errors"][0]["message"]
        assert "作業" in shown[0] and "Mini" in shown[0] and win.session.dirty and not store.suspended
        press(win, "保存せずに始める", shown)
        assert ask(qtbot, root, "work", "begin", "作業")["data"]["state"] == "active"
        assert store.suspended and not win.session.dirty and path.read_bytes() == before and not gen.newer(store)
        ask(qtbot, root, "work", "end")
        qtbot.waitUntil(lambda: not store.suspended, timeout=5000)
        win.operate(dict(type="SetGroupOpacity", enabled=True))
        press(win, "保存して始める", shown)
        assert ask(qtbot, root, "work", "begin", "作業")["data"]["state"] == "active"
        assert store.suspended and not win.session.dirty and path.read_bytes() != before and len(shown) == 3
        ask(qtbot, root, "work", "end")
        qtbot.waitUntil(lambda: not store.suspended, timeout=5000)
        # 保存も破棄もできる状態に戻り、変更がなければ尋ねない
        assert ask(qtbot, root, "work", "begin", "作業")["data"]["state"] == "active" and len(shown) == 3
        ask(qtbot, root, "work", "end")
        qtbot.waitUntil(lambda: not store.suspended, timeout=5000)
        win.close()


def test_unanswered_is_withdrawn(root, qtbot):
    with Storage(root).editor() as store:
        win = window(store, qtbot)
        win.load("Mini")
        win.operate(dict(type="SetGroupOpacity", enabled=True))
        process = subprocess.Popen([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1])\n"
                                    "from sprite_master.adapters import work\nfrom pathlib import Path\n"
                                    "work.begin(Path(sys.argv[2]), '作業', wait=1.5)", str(ROOT), str(root)], stderr=subprocess.PIPE)
        qtbot.waitUntil(lambda: win.work_lock.asking is not None, timeout=15000)
        qtbot.waitUntil(lambda: win.work_lock.asking is None, timeout=15000)
        process.communicate()
        assert process.returncode and win.session.dirty and not store.suspended
        win.session.doc = win.session.base
        win.close()


def test_backup_is_offered(root, qtbot, monkeypatch):
    """異常終了の後に、最後に保存した後の自動保存を読み込める。"""
    path, shown = root/"Mini/Mini.json", []
    def answer(value):
        monkeypatch.setattr(management, "choose", lambda *a, **k: shown.append(a[3]) or value)
    with Storage(root).editor() as store:
        win = window(store, qtbot)
        win.load("Mini")
        before = path.read_bytes()
        win.operate(dict(type="SetGroupOpacity", enabled=True))
        win.management.tick()
        win.work_lock.stop()
        win.management.timer.stop()
    with Storage(root).editor() as store:
        again = window(store, qtbot)
        answer(None)
        again.management.recover_project()
        assert "Mini" in shown[0] and not any(tab.dirty for tab in again.sessions) and gen.newer(store)
        answer(0)
        again.management.recover_project()
        assert again.session.dirty and again.session.doc.definition["useGroupOpacity"] and path.read_bytes() == before
        assert again.save() and path.read_bytes() != before and not gen.newer(store)
        again.management.recover_project()
        assert len(shown) == 2
        # 元の内容に戻したら、次に開くときに尋ねない
        again.operate(dict(type="SetGroupOpacity", enabled=False))
        again.management.tick()
        assert gen.newer(store)
        again.session.doc = again.session.base
        again.close()
        assert not gen.newer(store)


def test_delete_recovery_data(root, qtbot, monkeypatch):
    """「バックアップの削除」は、尋ねた自動保存だけを消し、制作データと正式なバックアップは残す。"""
    from sprite_master.gui import asking
    path = root/"Mini/Mini.json"
    with Storage(root).editor() as store:
        win = window(store, qtbot)
        win.load("Mini")
        gen.command(store, "Mini", "backup", {}, True)
        for enabled in (True, False, True):             # 以前の世代も残っている状態にする
            win.operate(dict(type="SetGroupOpacity", enabled=enabled))
            win.management.tick()
        win.project.change_settings(dict(name="変更"))
        win.management.tick()
        assert store.draft() and gen.newer(store)
        monkeypatch.setattr(win, "may_close", lambda *a: True)
    before = path.read_bytes()
    with Storage(root).editor() as store:
        again = window(store, qtbot)
        shown = []

        def press(box):
            shown.append([b.text() for b in box.buttons()])
            next(b for b in box.buttons() if b.text() == "バックアップの削除").click()

        monkeypatch.setattr(asking.QMessageBox, "exec", press)
        again.management.recover_project()
        assert set(shown[0]) == {"読み込む", "バックアップの削除", "読み込まない"}
        assert "削除しました" in again.statusBar().currentMessage()
        assert store.draft() is None and not gen.newer(store) and not again.unsaved()
        assert [i["kind"] for i in gen.listing(root, "Mini")] == ["Backup"] and path.read_bytes() == before
        again.management.recover_project()
        assert len(shown) == 1


def test_busy_screen_times_out(root, qtbot):
    with Storage(root).editor() as store:
        win = window(store, qtbot)
        win.work_lock.timer.stop()
        with pytest.raises(Problem, match="答えがない"):
            state.begin(root, "作業", wait=.3)
        assert state.read(root).state == state.IDLE and not store.suspended
        win.close()


def test_force_release(root, qtbot):
    with Storage(root).editor() as store:
        win = window(store, qtbot)
        win.show()
        win.load("Mini")
        begin(qtbot, root)
        curtain = win.work_lock.curtain
        qtbot.mouseClick(curtain.ask, LEFT)
        assert curtain.accept.isVisible()
        qtbot.mouseClick(curtain.cancel, LEFT)
        assert store.suspended and curtain.ask.isVisible()
        # AI が書き込んでいる間は解除できない
        with lock(root, editor=True):
            qtbot.mouseClick(curtain.ask, LEFT)
            qtbot.mouseClick(curtain.accept, LEFT)
            assert store.suspended and curtain.isVisible() and "書き込んでいる" in curtain.detail.text()
        qtbot.mouseClick(curtain.ask, LEFT)
        qtbot.mouseClick(curtain.accept, LEFT)
        assert not store.suspended and not curtain.isVisible()
        win.close()
    # 画面を閉じた後も、作業を始め直すまで断る
    answer = subprocess.run([sys.executable, "-P", "-m", "sprite_master", "create", "New", "--json"], cwd=root, capture_output=True)
    assert answer.returncode == 5 and "強制解除" in checked(answer.stdout, "CommandResult")["errors"][0]["message"]
    cli(root, "work", "begin", "再開")
    cli(root, "create", "New")


def test_abandoned_work_returns(root, qtbot):
    with Storage(root).editor() as store:
        win = window(store, qtbot)
        begin(qtbot, root)
        age(root, state.TIMEOUT-60)
        win.work_lock.check()
        assert store.suspended and "自動で解除" in win.work_lock.curtain.detail.text()
        # 読み取りだけでも、作業が続いていると判断する
        cli(root, "list")
        assert state.read(root).quiet < 60
        age(root, state.TIMEOUT+1)
        win.work_lock.check()
        assert not store.suspended and state.read(root).state == state.IDLE
        cli(root, "create", "New", status=5)
        win.close()


def test_open_during_work(root, qtbot):
    cli(root, "work", "begin", "作業")
    with Storage(root).editor() as store:
        assert store.suspended
        win = window(store, qtbot)
        win.show()
        win.load("Mini")
        assert win.work_lock.curtain.isVisible() and not win.statusBar().errors
        cli(root, "create", "New")
        cli(root, "work", "end")
        qtbot.waitUntil(lambda: not store.suspended, timeout=5000)
        # 作業中に開いた項目の履歴は、戻ってから保存する
        assert json.loads((root/".SpriteMaster/Settings.json").read_bytes())["recent"] == ["Mini"]
        begin(qtbot, root)
        win.close()
    # 画面を閉じても作業は続く
    assert cli(root, "work", "status")["state"] == "active"


def test_broken_record_is_ignored(root):
    path = root/".SpriteMaster/Work.json"
    path.parent.mkdir()
    for raw in (b"", b"[]", b'{"state":"active"}'):
        path.write_bytes(raw)
        assert state.read(root).state == state.IDLE
    cli(root, "create", "New")
    # 期限の切れた記録は、時間をおいた別のコマンドで復活しない
    cli(root, "work", "begin", "作業")
    age(root, state.TIMEOUT+1)
    cli(root, "list")
    assert cli(root, "work", "status")["state"] == "idle"
    # 5 分を超えた 1 回のコマンドの終わりでは、作業を続ける
    assert state.touch(root, revive=True) and state.read(root).state == state.ACTIVE
