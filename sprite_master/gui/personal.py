"""アプリ共通の個人設定。開いたプロジェクトの履歴など、すべてのプロジェクトに共通のものを、ツールのフォルダに保存する。"""

from pathlib import Path
import sys

from PySide6.QtCore import QSettings

from ..adapters.locking import SYSTEM as FOLDER

FILE = "Settings.ini"
NAME = "SpriteMaster"                   # 以前の保存先の名前
moved = set()                           # 移行を確かめた保存先


def former():
    """以前の保存先。Windows ではレジストリ。"""
    store = QSettings(NAME, "Editor")
    store.setFallbacksEnabled(False)
    return store


def settings():
    path = FOLDER/FILE
    store = QSettings(str(path), QSettings.Format.IniFormat)
    if path not in moved:
        moved.add(path)
        move(store)
    return store


def move(store):
    """以前の保存先の設定を移し、書けたことを確かめてから、元を消す。新しい側にある値を優先する。"""
    old = former()
    native = old.format() == QSettings.Format.NativeFormat
    keys = old.allKeys()
    if not keys:
        del old
        if native and sys.platform == "win32":
            delete_keys(NAME)  # Qt は、読むために開くだけでも空のキーを作る
        return
    for key in keys:
        if not store.contains(key):
            store.setValue(key, old.value(key))
    store.sync()
    if store.status() != QSettings.Status.NoError or not Path(store.fileName()).is_file():
        return                          # 書けなければ残し、次の起動でやり直す
    old.clear()
    old.sync()
    del old                             # Qt が開いているキーを閉じてから消す
    if native and sys.platform == "win32":
        delete_keys(NAME)


def delete_keys(name):
    """空になったレジストリのキーを消す。下にほかのものが残っていれば、消さない。"""
    import winreg
    for path in (f"Software\\{name}\\Editor", f"Software\\{name}"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                if any(winreg.QueryInfoKey(key)[:2]):
                    return
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
        except FileNotFoundError:
            pass
        except OSError:
            return
