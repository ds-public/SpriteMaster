"""ファイル、フォルダ、色を選ぶ画面。

Qt は、これらの画面を破棄するときに、最後に見た場所や作った色を、レジストリの QtProject（ほかの OS では
利用者の設定フォルダ）に書く。止める設定がないため、書かれた直後に、破棄する前の内容へ戻す。
次に使うために残す値は、アプリ共通の個人設定に保存する。
"""

from contextlib import contextmanager
from pathlib import Path
import sys

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QFileDialog
from shiboken6 import delete

from .asking import rename_ok
from .personal import settings

QT = "Software\\QtProject"
LAST, CUSTOM = "dialogs/folder", "dialogs/colors"


def read_registry(path=None):
    """{キー: {名前: (値, 型)}}。親を先に並べる。"""
    import winreg
    path = path or QT
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            keys, values, _ = winreg.QueryInfoKey(key)
            found = {path: {name: (value, kind) for name, value, kind in (winreg.EnumValue(key, i) for i in range(values))}}
            names = [winreg.EnumKey(key, i) for i in range(keys)]
    except FileNotFoundError:
        return {}
    for name in names:
        found |= read_registry(path+"\\"+name)
    return found


def restore_registry(before):
    import winreg
    after = read_registry()
    for path in reversed(after):
        if path not in before:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    for path, values in before.items():
        now = after.get(path, {})
        if now == values and path in after:
            continue
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            for name in now.keys()-values.keys():
                winreg.DeleteValue(key, name)
            for name, (value, kind) in values.items():
                if now.get(name) != (value, kind):
                    winreg.SetValueEx(key, name, 0, kind, value)


@contextmanager
def untouched():
    """この間に Qt が書いた内容を取り消す。ほかの Qt のアプリの記録は変えない。"""
    if sys.platform == "win32":
        before = read_registry()
        try:
            yield
        finally:
            restore_registry(before)
        return
    store = QSettings(QSettings.Scope.UserScope, "QtProject")
    store.setFallbacksEnabled(False)
    before = {key: store.value(key) for key in store.allKeys()}
    try:
        yield
    finally:
        store.sync()
        for key in store.allKeys():
            if key not in before:
                store.remove(key)
        for key, value in before.items():
            if store.value(key) != value:
                store.setValue(key, value)
        store.sync()
        if not before:
            Path(store.fileName()).unlink(missing_ok=True)


def close(dialog):
    with untouched():
        delete(dialog)


def pick(parent, title, place, filters, mode, *, save=False, name=""):
    """選んだパスの一覧。place がなければ、前に選んだ場所から始める。"""
    dialog = QFileDialog(parent, title, place or settings().value(LAST, "", str), filters)
    try:
        dialog.setFileMode(mode)
        if mode == QFileDialog.FileMode.Directory:
            dialog.setOption(QFileDialog.Option.ShowDirsOnly)
        if save:
            dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        if name:
            dialog.selectFile(name)
        paths = dialog.selectedFiles() if dialog.exec() else []
    finally:
        close(dialog)
    if paths:
        path = Path(paths[0])
        settings().setValue(LAST, str(path if mode == QFileDialog.FileMode.Directory else path.parent))
    return paths


def open_file(parent, title, filters, place=""):
    return next(iter(pick(parent, title, place, filters, QFileDialog.FileMode.ExistingFile)), "")


def open_files(parent, title, filters, place=""):
    return pick(parent, title, place, filters, QFileDialog.FileMode.ExistingFiles)


def save_file(parent, title, filters, name=""):
    return next(iter(pick(parent, title, "", filters, QFileDialog.FileMode.AnyFile, save=True, name=name)), "")


def open_folder(parent, title, place=""):
    return next(iter(pick(parent, title, place, "", QFileDialog.FileMode.Directory)), "")


def choose_color(parent, title, color, *, alpha=False):
    """選んだ色。やめたら None。画面で作った色は、次の起動でも使えるように残す。"""
    store = settings()
    saved = store.value(CUSTOM, "", str)
    for i, name in enumerate(saved.split()[:QColorDialog.customCount()]):
        if QColor.isValidColorName(name):
            QColorDialog.setCustomColor(i, QColor(name))
    dialog = QColorDialog(QColor(color), parent)
    try:
        dialog.setWindowTitle(title)
        dialog.setOption(QColorDialog.ColorDialogOption.ShowAlphaChannel, alpha)
        rename_ok(dialog)
        before = custom_colors()
        chosen = dialog.selectedColor() if dialog.exec() else None
        if custom_colors() != before:
            store.setValue(CUSTOM, custom_colors())
    finally:
        close(dialog)
    return chosen


def custom_colors():
    return " ".join(QColorDialog.customColor(i).name(QColor.NameFormat.HexArgb) for i in range(QColorDialog.customCount()))
