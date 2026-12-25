"""アプリ共通の個人設定と、ツールのフォルダの外に情報を残さないことを確認する。"""

from pathlib import Path
import re
import subprocess
from threading import Thread

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QFileDialog, QPushButton
import pytest
from shiboken6 import delete

from sprite_master.adapters import delivery, locking
from sprite_master.core.model import Problem
from sprite_master.gui import dialogs, personal, start

ROOT = Path(__file__).resolve().parents[2]
FOLDER = personal.FOLDER                # 試験用に差し替える前の値
FORMER = personal.former


def test_place(qtbot):
    assert FOLDER == ROOT/".system"
    if (ROOT/".git").exists():
        found = subprocess.run(["git", "check-ignore", ".system/Settings.ini"], cwd=ROOT, capture_output=True)
        assert found.returncode == 0
    assert start.recent_roots() == [] and not personal.FOLDER.exists()          # 読むだけでは作らない
    start.remember_root(ROOT)
    assert start.recent_roots() == [str(ROOT)] and (personal.FOLDER/personal.FILE).is_file()


def test_move(qtbot, tmp_path):
    old = personal.former()
    values = {"theme": "light", "tips/enabled": False, "history/count": 7, start.KEY: '["D:\\\\制作\\\\作品"]'}
    for key, value in values.items():
        old.setValue(key, value)
    old.sync()
    # 新しい側に既にある値は変えない
    ready = QSettings(str(personal.FOLDER/personal.FILE), QSettings.Format.IniFormat)
    ready.setValue("theme", "dark")
    ready.sync()
    store = personal.settings()
    assert store.value("theme") == "dark" and store.value("tips/enabled", True, bool) is False
    assert store.value("history/count", 0, int) == 7 and start.recent_roots() == ["D:\\制作\\作品"]
    assert personal.former().allKeys() == []


def test_move_failure_keeps_the_former(qtbot, monkeypatch, tmp_path):
    old = personal.former()
    old.setValue("theme", "light")
    old.sync()
    (tmp_path/"file").write_text("")
    monkeypatch.setattr(personal, "FOLDER", tmp_path/"file")                   # フォルダを作れない場所
    assert personal.settings().value("theme") == "light"                       # この起動の間は使える
    assert personal.former().value("theme") == "light"


def test_former_is_the_registry():
    """実際のレジストリで、試験専用の名前を使い、キーごと消えることを確かめる。"""
    winreg = pytest.importorskip("winreg")
    path = "Software\\SpriteMasterTest"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path+"\\Editor\\roots") as key:
        winreg.SetValueEx(key, "recent", 0, winreg.REG_SZ, "[]")
    try:
        old = QSettings("SpriteMasterTest", "Editor")
        assert old.allKeys() == ["roots/recent"]
        old.clear()
        old.sync()
        del old
        personal.delete_keys("SpriteMasterTest")
        with pytest.raises(OSError):
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
    finally:
        personal.delete_keys("SpriteMasterTest")


def test_start_leaves_no_registry_key(qtbot, monkeypatch, tmp_path):
    """Qt は、読むために開くだけでもキーを作る。以前の設定がない起動でも、空のキーを残さない。"""
    winreg = pytest.importorskip("winreg")
    monkeypatch.setattr(personal, "NAME", "SpriteMasterTest")
    monkeypatch.setattr(personal, "former", FORMER)
    store = QSettings(str(tmp_path/"new.ini"), QSettings.Format.IniFormat)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Software\\SpriteMasterTest\\Editor") as key:
        winreg.SetValueEx(key, "theme", 0, winreg.REG_SZ, "light")
    for _ in range(2):
        personal.move(store)
        assert store.value("theme") == "light"
        with pytest.raises(OSError):
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Software\\SpriteMasterTest")


# フォルダの外に情報を残さない

def test_only_dialogs_uses_the_qt_dialogs():
    """Qt の選択画面を直接使うと、レジストリに記録が残る。"""
    for path in (ROOT/"sprite_master").rglob("*.py"):
        text = path.read_text("utf8")
        assert path.name == "dialogs.py" or not re.search("QFileDialog|QColorDialog|QFontDialog", text), path
        assert path.name in ("dialogs.py", "personal.py") or "QSettings" not in text, path
        assert not re.search(r"gettempdir|mkdtemp|QStandardPaths|expanduser|Path\.home", text), path
    assert "--no-cache-dir" in (ROOT/"tools/setup_env.py").read_text("utf8")


@pytest.fixture
def qt_records(monkeypatch):
    winreg = pytest.importorskip("winreg")
    before = dialogs.read_registry()
    yield before
    dialogs.restore_registry(before)
    assert winreg and dialogs.read_registry() == before


def test_file_dialog_leaves_nothing(qtbot, monkeypatch, tmp_path, qt_records):
    (tmp_path/"a.json").write_text("{}")
    folder = tmp_path/"入れ物"
    folder.mkdir()
    # 何もしなければ、Qt が書くことを確かめる（書かなくなれば、この処理は要らない）
    plain = QFileDialog(None, "", str(folder))
    plain.setOption(QFileDialog.Option.DontUseNativeDialog)
    delete(plain)
    assert dialogs.read_registry() != qt_records
    dialogs.restore_registry(qt_records)
    assert dialogs.read_registry() == qt_records

    def run(dialog):
        dialog.show()
        dialog.selectFile(str(tmp_path/"a.json"))
        return 1
    monkeypatch.setattr(QFileDialog, "exec", run)
    assert [Path(p) for p in dialogs.open_files(None, "", "*.json", str(tmp_path))] == [tmp_path/"a.json"]
    assert Path(dialogs.open_file(None, "", "*.json", str(tmp_path))) == tmp_path/"a.json"
    assert dialogs.read_registry() == qt_records
    assert Path(personal.settings().value(dialogs.LAST)) == tmp_path
    seen = []
    monkeypatch.setattr(QFileDialog, "exec", lambda d: seen.append((Path(d.directory().path()), d.selectedFiles())) or 0)
    assert dialogs.open_file(None, "", "*.json") == "" and seen[0][0] == tmp_path          # 前に選んだ場所から始める
    assert dialogs.save_file(None, "", "*.json", "New.json") == "" and Path(seen[1][1][0]).name == "New.json"
    assert dialogs.open_folder(None, "", str(folder)) == "" and seen[2][0] == folder
    assert dialogs.read_registry() == qt_records


def test_registry_is_restored_exactly(monkeypatch):
    """何もなかった場合は、キーごと消す。ほかのアプリの値は、型も含めて戻す。"""
    winreg = pytest.importorskip("winreg")
    monkeypatch.setattr(dialogs, "QT", "Software\\SpriteMasterTest")
    path = "Software\\SpriteMasterTest"
    with dialogs.untouched():
        winreg.CreateKey(winreg.HKEY_CURRENT_USER, path+"\\A\\B").Close()
    assert dialogs.read_registry() == {}
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path+"\\A") as key:
            winreg.SetValueEx(key, "list", 0, winreg.REG_MULTI_SZ, ["x", "y"])
            winreg.SetValueEx(key, "raw", 0, winreg.REG_BINARY, b"\0\1")
            before = dialogs.read_registry()
            with dialogs.untouched():
                winreg.SetValueEx(key, "list", 0, winreg.REG_SZ, "z")
                winreg.DeleteValue(key, "raw")
                winreg.SetValueEx(key, "new", 0, winreg.REG_DWORD, 1)
            assert dialogs.read_registry() == before
    finally:
        dialogs.restore_registry({})
    assert dialogs.read_registry() == {}


def test_color_dialog_leaves_nothing(qtbot, monkeypatch, qt_records):
    def run(dialog):
        dialog.show()
        dialog.setCurrentColor(QColor("#80123456"))
        next(b for b in dialog.findChildren(QPushButton) if "Custom" in b.text()).click()
        return 1
    monkeypatch.setattr(QColorDialog, "exec", run)
    monkeypatch.setattr(QColorDialog, "selectedColor", QColorDialog.currentColor)
    assert dialogs.choose_color(None, "", QColor("red"), alpha=True).name(QColor.NameFormat.HexArgb) == "#80123456"
    assert dialogs.read_registry() == qt_records
    saved = personal.settings().value(dialogs.CUSTOM)
    assert "123456" in saved
    # 次の起動でも、作った色を使える
    for i in range(QColorDialog.customCount()):
        QColorDialog.setCustomColor(i, QColor("white"))
    monkeypatch.setattr(QColorDialog, "exec", lambda _: 0)
    assert dialogs.choose_color(None, "", QColor("red")) is None and dialogs.custom_colors() == saved


def test_output_lock_is_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(locking, "SYSTEM", tmp_path/".system")
    out = tmp_path/"Build"
    with delivery.locked([out]):
        files = list((tmp_path/".system/Locks").iterdir())
        assert [path.stem for path in files] == [delivery.identity(out)]
        with pytest.raises(Problem) as error, delivery.locked([out]):
            pass
        assert error.value.code == "SESSION_LOCKED" and files[0].exists()
    assert not list((tmp_path/".system/Locks").iterdir())
    files[0].touch()                    # 強制終了で残ったファイルがあっても使え、次に消える
    with delivery.locked([out]):
        pass
    assert not files[0].exists()


def test_output_lock_under_contention(tmp_path, monkeypatch):
    monkeypatch.setattr(locking, "SYSTEM", tmp_path/".system")
    inside, clashes, done = [], [], []

    def work():
        for _ in range(150):
            try:
                with locking.output_lock("key"):
                    inside.append(1)
                    clashes.extend([1]*(len(inside) > 1))
                    inside.pop()
                    done.append(1)
            except Problem:
                pass
    threads = [Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert done and not clashes and not list((tmp_path/".system/Locks").iterdir())
