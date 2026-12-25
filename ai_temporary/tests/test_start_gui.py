"""プロジェクトの選択・作成、管理ファイル（*.sm.json）、自動で開く設定を確認する。"""

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import time
from types import SimpleNamespace

from PySide6 import QtWidgets
from PySide6.QtWidgets import QDialog, QMessageBox
import pytest

from sprite_master import bootstrap
from sprite_master.adapters import work as ai, workspace as ws
from sprite_master.adapters.storage import Storage
from sprite_master.application.editing import apply
from sprite_master.core.model import Problem
from sprite_master.gui import catalog, dialogs, start, tips
from sprite_master.gui.window import Window
from test_p2 import work
from test_p3_gui import leave

HEAD = dict(type="Project", formatVersion=1)
BUTTONS = QMessageBox.StandardButton
REAL = QtWidgets.QApplication


def put(root, file=None, **values):
    root.mkdir(exist_ok=True)
    path = root/(file or f"{root.name}.sm.json")
    path.write_text(json.dumps(HEAD | values), encoding="utf8")
    return path


def fresh(root, qtbot, name="新作"):
    store = Storage(root, fresh=True)
    context = store.editor()
    context.__enter__()
    win = Window(store)
    qtbot.addWidget(win, before_close_func=leave)
    win.project.change_settings(dict(name=name))
    win.management.restore_tabs()
    return store, win, context


def files(root):
    return sorted(path.name for path in root.iterdir())


def rows(dialog):
    return [dialog.rows.item(i) for i in range(dialog.rows.count())]


# 管理ファイル

def test_file_name(tmp_path, monkeypatch):
    root = tmp_path/"Game"
    root.mkdir()
    assert ws.project_file(root) == "Game.sm.json" and ws.project_files(root) == {}
    put(root, ws.LEGACY, name="旧")
    assert ws.project_file(root) == ws.LEGACY and ws.project_file(root, saving=True) == "Game.sm.json"
    # フォルダを改名やコピーした後も、元の管理ファイルを使う
    put(root, "Other.sm.json", name="別")
    assert Storage(root).project()["name"] == "別" and ws.project_file(root, saving=True) == "Other.sm.json"
    put(root, "Third.sm.json")
    with pytest.raises(Problem, match="複数"):
        ws.project_file(root)
    put(root, name="同名")
    assert Storage(root).project()["name"] == "同名"
    inner = root/"Players"
    inner.mkdir()
    monkeypatch.chdir(inner)
    monkeypatch.delenv("SPRITEMASTER_ROOT", raising=False)
    assert ws.root_path() == root


def test_legacy_is_replaced(work):
    """以前の名前は読め、設定を保存すると、1 回の保存で新しい名前に替わる。"""
    put(work, ws.LEGACY, preview=dict(width=64))
    store = Storage(work)
    assert store.project()["preview"] == dict(width=64) and store.read("Mini").project["preview"]["width"] == 64
    op = json.dumps(dict(type="Operations", formatVersion=2, operations=[dict(type="SetProject", values=dict(name="名前"))])).encode()
    result = apply(store, ".", op, {})
    new = f"{work.name}.sm.json"
    assert result["createdFiles"] == [new] and result["deletedFiles"] == [ws.LEGACY]
    assert not (work/ws.LEGACY).exists()
    assert store.project() == HEAD | dict(preview=dict(width=64), name="名前")


def test_save_all_completes_the_file(work, qtbot):
    """すべて保存では、管理ファイルがないか以前の名前のプロジェクトに、新しい名前のファイルを揃える。"""
    put(work, ws.LEGACY, preview=dict(width=64))
    with Storage(work).editor() as store:
        win = Window(store)
        qtbot.addWidget(win, before_close_func=leave)
        assert win.load("Mini") and not win.management.save_everything.isEnabled()
        win.operate(dict(type="AddElement", element=dict(id="Later")))
        assert win.save() and (work/ws.LEGACY).exists()
        win.operate(dict(type="AddElement", element=dict(id="More")))
        assert win.management.save_all()
        assert not (work/ws.LEGACY).exists() and store.filed()
        assert store.project()["preview"]["width"] == 64 and store.project()["name"] == work.name
        assert not win.unsaved() and "More" in store.read("Mini").nodes


# 新しいプロジェクト

def test_nothing_is_written_before_save(tmp_path, qtbot, monkeypatch):
    root = tmp_path/"New"
    root.mkdir()
    store, win, context = fresh(root, qtbot)
    try:
        assert win.windowTitle().startswith("新作（作業中・未保存の変更あり）") and win.management.save_everything.isEnabled()
        win.management.tick()
        win.management.set_interval(5)
        win.work_lock.check()
        win.project_count.refresh()
        win.management.recover_project()
        assert files(root) == [] and store.fresh
        # 保存しなければ、フォルダは空のままで、一覧にも加えない
        asked = []
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or answers.pop(0))
        answers = [BUTTONS.Cancel, BUTTONS.Discard]
        assert not win.close() and win.close()
        assert "新しいプロジェクト" in asked[0] and files(root) == [] and start.recent_roots() == []
    finally:
        context.__exit__(None, None, None)
    assert files(root) == []


def test_first_save(tmp_path, qtbot):
    root = tmp_path/"New"
    root.mkdir()
    store, win, context = fresh(root, qtbot)
    try:
        win.management.set_interval(30)
        win.management.save_everything.trigger()
        assert files(root) == [".SpriteMaster", "New.sm.json"] and not win.unsaved()
        data = json.loads((root/"New.sm.json").read_bytes())
        assert data.pop("savedAt") and data == HEAD | dict(name="新作")
        assert start.recent_roots() == [str(root)]
        # 保存する前に変えた個人設定も残り、以後はほかの画面を断る
        assert json.loads((root/".SpriteMaster/Settings.json").read_bytes())["autoMinutes"] == 30
        assert ai.screen_open(root)
        with pytest.raises(Problem, match="使用中"):
            with Storage(root).editor():
                pass
    finally:
        context.__exit__(None, None, None)
    assert not ai.screen_open(root)


def test_creating_saves_the_project_first(tmp_path, qtbot, monkeypatch):
    root = tmp_path/"New"
    root.mkdir()
    store, win, context = fresh(root, qtbot)
    try:
        def accept(dialog):
            fields = dialog.findChildren(QtWidgets.QLineEdit)
            fields[1].setText("Hero")
            return 1

        monkeypatch.setattr(QDialog, "exec", accept)
        catalog.create(win)
        assert files(root) == [".SpriteMaster", "Hero", "New.sm.json"] and win.session.doc.target == "Hero"
        assert not store.fresh and not win.unsaved()
    finally:
        context.__exit__(None, None, None)


def test_failed_first_save_can_be_retried(tmp_path, qtbot, monkeypatch):
    root = tmp_path/"New"
    root.mkdir()
    store, win, context = fresh(root, qtbot)
    try:
        monkeypatch.setattr(QMessageBox, "warning", lambda *a: None)
        from sprite_master.adapters.locking import lock
        with lock(root, editor=True):
            assert not win.save_project()
            assert store.fresh and win.unsaved() and not (root/"New.sm.json").exists()
        assert win.save_project() and not store.fresh and start.recent_roots() == [str(root)]
    finally:
        context.__exit__(None, None, None)


def test_ai_starts_before_first_save(tmp_path, qtbot):
    root = tmp_path/"New"
    root.mkdir()
    store, win, context = fresh(root, qtbot)
    try:
        ai.begin(root, "作業", wait=0)
        win.work_lock.discard()
        win.work_lock.give(ai.read(root))
        assert store.suspended and not store.fresh and ai.screen_open(root)
        ai.end(root)
        win.work_lock.check()
        assert not store.suspended and store._edit
    finally:
        context.__exit__(None, None, None)


def test_new_dialog(tmp_path, qtbot):
    dialog = start.NewProjectDialog(None, tmp_path)
    qtbot.addWidget(dialog)
    (tmp_path/"Used").mkdir()
    (tmp_path/"Used/a.txt").write_text("a")
    (tmp_path/"Empty").mkdir()
    for name, folder, enabled in (("", "Game", False), ("  ", "Game", False), ("新作", "", False), ("新作", "ゲーム", False),
                                  ("新作", "a/b", False), ("新作", "NUL", False), ("新作", "Used", False),
                                  ("新作", "Empty", True), ("新作", "Game", True)):
        dialog.name.setText(name)
        dialog.folder.setText(folder)
        assert dialog.create_button.isEnabled() == enabled, (name, folder)
        assert bool(dialog.notice.text()) != enabled
    dialog.create_button.click()
    assert dialog.path == str(tmp_path/"Game") and files(tmp_path/"Game") == []


# 選択の画面

def test_list(tmp_path, qtbot):
    good, plain, used, bad, gone = (tmp_path/name for name in ("Good", "Plain", "Used", "Bad", "Gone"))
    put(good, name="よい作品", memo="一行目\n二行目", savedAt="2026-01-02T03:04:05Z")
    for root in (plain, gone, used/".SpriteMaster"):
        root.mkdir(parents=True)
    put(bad).write_text("{", encoding="utf8")
    for root in (good, plain, used, gone, bad):
        start.remember_root(root)
    gone.rmdir()
    away = next(f"{c}:\\Work" for c in "QWXYZ" if not Path(f"{c}:\\").exists())
    store = start.settings()
    store.setValue(start.KEY, json.dumps([*start.recent_roots(), away]))
    # 削除されたもの、壊れたもの、管理ファイルも .SpriteMaster もないものは、記録からも除く。
    # ドライブごと見えないものは残す
    names = start.existing_roots()
    assert names == [str(used), str(good), away] == start.recent_roots()
    assert bad.is_dir() and plain.is_dir()
    dialog = start.RootDialog(names)
    qtbot.addWidget(dialog)
    simple, titled, absent = rows(dialog)
    saved = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc).astimezone()
    assert titled.data(start.PARTS) == ("よい作品", f"保存 {saved:%Y/%m/%d %H:%M}", str(good))
    assert simple.data(start.PARTS) == ("Used", "", str(used))
    assert not absent.flags() and "見つかりません" in absent.text()
    assert dialog.path == str(used) and dialog.open_button.isEnabled() and dialog.notice.isHidden()
    # 記録がない以前のファイルは、更新日時を示す
    put(good)
    assert abs(start.examine(good).saved.timestamp()-(good/"Good.sm.json").stat().st_mtime) < 1


def test_memo_tips(tmp_path, qtbot, monkeypatch):
    long, none = tmp_path/"Long", tmp_path/"None"
    put(long, memo="長い説明"*200)
    put(none)
    monkeypatch.setattr(tips, "active", lambda: True)
    dialog = start.RootDialog([str(long), str(none)])
    qtbot.addWidget(dialog)
    dialog.show()
    label = dialog.tips.label
    dialog.rows.itemEntered.emit(dialog.rows.item(0))
    assert label.isVisible() and label.text() == "長い説明"*200 and label.width() <= tips.MAX_WIDTH and label.height() > 60
    dialog.rows.itemEntered.emit(dialog.rows.item(1))
    assert not label.isVisible()
    put(long, memo="短い")
    dialog.fill([str(long)])
    dialog.rows.itemEntered.emit(dialog.rows.item(0))
    assert label.width() < 200
    monkeypatch.setattr(tips.Tips, "enabled", False)
    dialog.rows.itemEntered.emit(dialog.rows.item(0))
    assert not label.isVisible()


def entries(dialog, index=0):
    return {action.text(): action for action in dialog.menu(dialog.rows.item(index)).actions()}


def edit(monkeypatch, name, memo):
    seen = []

    def fill(dialog):
        seen.append((dialog.name.text(), dialog.memo.toPlainText()))
        dialog.name.setText(name)
        dialog.memo.setPlainText(memo)
        assert dialog.set_button.isEnabled()
        return 1

    monkeypatch.setattr(start.DescribeDialog, "exec", fill)
    return seen


def test_row_menu(tmp_path, qtbot, monkeypatch):
    one, two = tmp_path/"One", tmp_path/"Two"
    for root in (two, one):
        put(root, preview=dict(width=64))
        start.remember_root(root)
    dialog = start.RootDialog(start.existing_roots())
    qtbot.addWidget(dialog)
    for name, text in (("win32", "エクスプローラーで表示"), ("darwin", "Finderで表示"), ("linux", "ファイルマネージャーで表示")):
        with monkeypatch.context() as patch:
            patch.setattr(start.sys, "platform", name)
            assert list(entries(dialog)) == [text, "プロジェクトの表示名を設定", "リストからプロジェクトを削除"]
    assert all(not action.icon().isNull() for action in entries(dialog).values())
    # 右クリックと 3 点のボタンは、同じメニューを開く
    opened = []
    make = dialog.menu
    dialog.menu = lambda row: SimpleNamespace(exec=lambda point: opened.append(row.data(start.PATH)))
    dialog.rows.customContextMenuRequested.emit(dialog.rows.visualItemRect(dialog.rows.item(1)).center())
    dialog.rows.itemWidget(dialog.rows.item(0)).findChild(QtWidgets.QPushButton).click()
    dialog.rows.customContextMenuRequested.emit(dialog.rows.viewport().rect().bottomLeft())
    assert opened == [str(two), str(one)] and dialog.path == str(one)
    dialog.menu = make
    shown = []
    monkeypatch.setattr(start.QDesktopServices, "openUrl", lambda url: shown.append(url.toLocalFile()) or True)
    dialog.reveal(str(one))
    assert shown == [one.as_posix()]
    seen = edit(monkeypatch, " 名前 ", "説明\n二行目")
    next(a for a in dialog.menu(dialog.rows.item(1)).actions() if "表示名" in a.text()).trigger()
    qtbot.waitUntil(lambda: bool(seen))
    assert seen == [("Two", "")] and dialog.path == str(two)
    data = json.loads((two/"Two.sm.json").read_bytes())
    assert (data["name"], data["memo"], data["preview"]) == ("名前", "説明\n二行目", dict(width=64)) and data["savedAt"]
    assert dialog.rows.item(1).data(start.PARTS)[0] == "名前"
    # 説明は空にも戻せる。使用中のプロジェクトは変えず、理由を示す
    edit(monkeypatch, "名前", "")
    dialog.rename(str(two))
    assert Storage(two).project()["memo"] == ""
    edit(monkeypatch, "別名", "")
    with Storage(two).editor():
        dialog.rename(str(two))
    assert "使用中" in dialog.notice.text() and Storage(two).project()["name"] == "名前"
    dialog.remove(str(one))
    assert dialog.names() == [str(two)] == start.recent_roots() and (one/"One.sm.json").is_file()


def test_rename_open_project(tmp_path, qtbot, monkeypatch):
    root = tmp_path/"Game"
    put(root)
    with Storage(root).editor() as store:
        win = Window(store)
        qtbot.addWidget(win, before_close_func=leave)
        win.management.restore_tabs()
        dialog = start.RootDialog([str(root)], win)
        assert "開いています" in dialog.rows.item(0).text()
        edit(monkeypatch, "名前", "")
        dialog.rename(str(root))
        assert store.project()["name"] == "名前" and not win.unsaved() and win.windowTitle().startswith("名前（")
        # ほかに未保存の変更があれば、勝手に保存しない
        win.project.change_settings(dict(preview=dict(width=99)))
        edit(monkeypatch, "名前 2", "説明")
        dialog.rename(str(root))
        assert store.project()["name"] == "名前" and "すべて保存" in dialog.notice.text()
        assert "名前 2" in dialog.rows.item(0).text() and win.save_project()
        assert store.project() == HEAD | dict(name="名前 2", memo="説明", preview=dict(width=99))


# 保存した日時

def test_saved_at(work, qtbot, monkeypatch):
    path = put(work, savedAt="2020-01-01T00:00:00Z")
    stamp = lambda: json.loads(path.read_bytes())["savedAt"]
    path.write_text(json.dumps(json.loads(path.read_bytes())), encoding="utf8")        # 手で書いた、改行のない形
    with Storage(work).editor() as store:
        win = Window(store)
        qtbot.addWidget(win, before_close_func=leave)
        assert win.load("Mini") and win.load("Tree")
        assert "savedAt" not in store.project() and "savedAt" not in win.session.doc.project
        before = store.revision("Mini")
        win.operate(dict(type="AddElement", element=dict(id="Later")))
        # 未保存のプロジェクトの設定があっても、次の起動で古いものとして捨てない
        win.project.change_settings(dict(memo="説明"))
        win.management.tick()
        win.project.current, win.project.project = win.project.saved
        win.project.sync()
        time.sleep(.05)
        assert win.save() and stamp() > "2026"
        kept, saved = store.draft_dates()
        assert kept >= saved
        # 日時だけの変化は、ほかのタブの外部変更とみなさない
        assert store.revision("Mini") == before
        win.tabs.setCurrentIndex(0)
        win.operate(dict(type="AddElement", element=dict(id="Later")))
        assert win.save() and win.project.disk() == win.project.saved
        path.write_text(path.read_text("utf8").replace(stamp(), "2020-01-01T00:00:00Z"), encoding="utf8")
        assert win.save() and stamp() == "2020-01-01T00:00:00Z"          # 変更がなければ書かない


def test_saved_at_from_ai(work):
    """AI のコマンドでも記録し、管理ファイルがなければ作らない。値は操作から変えられない。"""
    op = lambda key: json.dumps(dict(type="Operations", formatVersion=2, operations=[dict(type="AddElement", element=dict(id=key))])).encode()
    store = Storage(work)
    apply(store, "Mini", op("A"), {})
    assert not store.filed()
    path = put(work)
    result = apply(store, "Mini", op("B"), {})
    assert json.loads(path.read_bytes())["savedAt"] and result["revision"] == store.revision("Mini")
    bad = json.dumps(dict(type="Operations", formatVersion=2, operations=[dict(type="SetProject", values=dict(savedAt="x"))])).encode()
    with pytest.raises(Problem):
        apply(store, ".", bad, {})


def test_buttons(tmp_path, qtbot, monkeypatch):
    dialog = start.RootDialog([])
    qtbot.addWidget(dialog)
    texts = {b.text(): b for b in dialog.findChildren(QtWidgets.QPushButton)}
    pick = texts["リストに無い既存のプロジェクトフォルダを選ぶ"]
    assert not dialog.open_button.isEnabled()
    filters, answer = [], ""
    monkeypatch.setattr(dialogs, "open_file", lambda *a: filters.append(a[2]) or answer)
    pick.click()
    assert "*.sm.json" in filters[0] and dialog.path is None
    bad = put(tmp_path/"Bad")
    bad.write_text("[]", encoding="utf8")
    answer = str(bad)
    pick.click()
    assert dialog.path is None and "開けません" in dialog.notice.text()
    put(tmp_path/"Good")
    answer = str(put(tmp_path/"Good", "Old.sm.json"))
    pick.click()
    assert dialog.path is None and "Good.sm.json" in dialog.notice.text()
    answer = str(tmp_path/"Good/Good.sm.json")
    pick.click()
    assert dialog.path == str(tmp_path/"Good") and dialog.values is None and dialog.result() == 1

    dialog = start.RootDialog([])
    qtbot.addWidget(dialog)
    monkeypatch.setattr(dialogs, "open_folder", lambda *a: str(tmp_path))

    def fill(new):
        new.name.setText(" 新作 ")
        new.folder.setText("New")
        new.memo.setPlainText("説明")
        new.create()
        return 1

    monkeypatch.setattr(start.NewProjectDialog, "exec", fill)
    next(b for b in dialog.findChildren(QtWidgets.QPushButton) if b.text() == "新規にプロジェクトを作成する").click()
    assert (dialog.path, dialog.values) == (str(tmp_path/"New"), dict(name="新作", memo="説明")) and files(tmp_path/"New") == []


# 起動

class App:
    """画面を実際には待たず、開いたウィンドウを steps に渡す。"""

    def __init__(self, steps, opened):
        self.steps, self.opened = steps, opened

    def __getattr__(self, name):
        return lambda *a: None

    def exec(self):
        window = next(w for w in REAL.topLevelWidgets()
                      if isinstance(w, Window) and w.isVisible())
        self.opened.append((str(window.storage.root), window.storage.fresh))
        if self.steps:
            self.steps.pop(0)(window)
        window.close()
        return 0


def launch(monkeypatch, chosen=(), steps=(), args=()):
    """(開いたプロジェクト, 選択の画面へ渡した値) を返す。"""
    opened, asked, chosen, steps = [], [], list(chosen), list(steps)
    monkeypatch.setattr(sys, "argv", ["gui", *args])
    monkeypatch.setattr(QtWidgets, "QApplication", lambda *a: App(steps, opened))
    monkeypatch.setattr(bootstrap, "_taskbar", lambda: None)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: BUTTONS.Discard)

    def choose(parent=None, notice=""):
        start.existing_roots()
        asked.append(notice)
        return chosen.pop(0) if chosen else None

    monkeypatch.setattr(start, "choose_root", choose)
    bootstrap._gui()
    monkeypatch.setattr(QtWidgets, "QApplication", REAL)
    return opened, asked


@pytest.fixture
def pair(tmp_path, qtbot):
    roots = tmp_path/"One", tmp_path/"Two"
    for root in roots:
        put(root)
        start.remember_root(root)
    return roots


def test_auto_open(pair, monkeypatch):
    one, two = pair
    assert launch(monkeypatch, [(str(one), None)]) == ([(str(one), False)], [""])
    start.RootDialog.set_auto(True)
    assert launch(monkeypatch) == ([(str(one), False)], [])
    # 途中で切り替えたら、次はそちらを開く
    assert launch(monkeypatch, steps=[lambda w: w.management.change_root(str(two))])[0] == [(str(one), False), (str(two), False)]
    assert launch(monkeypatch) == ([(str(two), False)], [])
    start.RootDialog.set_auto(False)
    assert launch(monkeypatch) == ([], [""])


def test_auto_open_missing(pair, monkeypatch):
    one, two = pair
    start.RootDialog.set_auto(True)
    shutil.rmtree(two)
    opened, asked = launch(monkeypatch, [(str(one), None)])
    assert opened == [(str(one), False)] and "見つかりません" in asked[0]
    assert start.recent_roots() == [str(one)]


def test_auto_open_broken(pair, monkeypatch):
    one, two = pair
    start.RootDialog.set_auto(True)
    (two/"Two.sm.json").write_text("{", encoding="utf8")
    opened, asked = launch(monkeypatch)
    assert opened == [] and str(two) in asked[0] and "リストから除きました" in asked[0]
    assert start.recent_roots() == [str(one)] and (two/"Two.sm.json").is_file()
    # .SpriteMaster の中の、途中で終わった保存の記録が壊れている場合
    put(two)
    start.remember_root(two)
    folder = two/".SpriteMaster/Transactions/abc"
    folder.mkdir(parents=True)
    (folder/"Transaction.json").write_text("{", encoding="utf8")
    opened, asked = launch(monkeypatch, [(str(one), None)])
    assert opened == [(str(one), False)] and "除きました" in asked[0] and start.recent_roots() == [str(one)]


def test_auto_open_unexpected(pair, monkeypatch):
    """予期しない失敗でも、起動するたびに落ちて画面を出せなくなることを防ぐ。"""
    from sprite_master.gui import management
    start.RootDialog.set_auto(True)
    monkeypatch.setattr(management.Management, "restore_view", lambda self: 1/0)
    opened, asked = launch(monkeypatch)
    assert opened == [] and len(asked) == 1 and "開けません" in asked[0]
    assert start.recent_roots()[0] == str(pair[1])


def test_auto_open_in_use(pair, monkeypatch):
    one, two = pair
    start.RootDialog.set_auto(True)
    with Storage(two).editor():
        opened, asked = launch(monkeypatch)
    assert opened == [] and "使用中" in asked[0] and start.recent_roots()[0] == str(two)


def test_launch_new(tmp_path, qtbot, monkeypatch):
    root = tmp_path/"New"
    root.mkdir()
    assert launch(monkeypatch, [(str(root), dict(name="新作", memo="説明"))])[0] == [(str(root), True)]
    assert files(root) == [] and start.recent_roots() == []
    launch(monkeypatch, [(str(root), dict(name="新作", memo="説明"))], [lambda w: w.management.save_all()])
    assert Storage(root).project() == HEAD | dict(name="新作", memo="説明") and start.recent_roots() == [str(root)]


def test_explicit_root_fails_without_choosing(tmp_path, qtbot, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: shown.append(a[2]))
    assert launch(monkeypatch, args=["--root", str(tmp_path/"None")]) == ([], []) and len(shown) == 1
