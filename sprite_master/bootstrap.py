"""Qt を初期化せず、CLI に同梱定義の読み取り処理を渡す。"""

import sys

from .adapters.json_io import SCHEMA_NAMES, load_schema
from .adapters.storage import Storage
from .cli import run


def main() -> int:
    return run(sys.argv[1:], SCHEMA_NAMES, load_schema, Storage)


def _alert(message):
    """pythonw にはコンソールがないため、画面を作る前の問題は Windows の標準ダイアログで伝える。"""
    if sys.stderr is None and sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "SpriteMaster", 0x30)
    else:
        print(message, file=sys.stderr)


def _taskbar():
    """タスクバーで Python と別のアプリとして扱わせ、ウィンドウのアイコンを表示させる。"""
    if sys.platform == "win32":
        import ctypes

        # 失敗しても Python のアイコンになるだけなので、結果は確かめない
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p("SpriteMaster.Gui"))


def gui_main() -> int:
    """画面を起動する。コンソールがなくても、起動できない理由を示す。"""
    try:
        return _gui()
    except ImportError as exc:
        _alert(f"画面の表示に必要なライブラリがありません。setup.bat を実行してください。\n{exc}")
        return 4
    except Exception as exc:
        import traceback

        _alert(f"SpriteMaster で予期しない問題が発生しました。\n{exc}\n\n{traceback.format_exc()[-1500:]}")
        return 1


def _gui():
    """プロジェクトフォルダの編集権をウィンドウの寿命に合わせる。"""
    import argparse
    import traceback
    from pathlib import Path

    from PySide6.QtCore import QLibraryInfo, QTranslator
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .core.model import Problem
    from .gui.start import choose_root, examine, forget_root, last_root, remember_root
    from .gui.window import Window

    class Parser(argparse.ArgumentParser):
        def _print_message(self, message, file=None):
            if message:
                _alert(message)

    parser = Parser(prog="spritemaster_gui")
    parser.add_argument("target", nargs="?", help="開く対象（プロジェクトフォルダ相対）")
    parser.add_argument("--root", help="プロジェクトフォルダ")
    parser.add_argument("--reset-window", action="store_true", help="ウィンドウ位置とサイズを初期化")
    args = parser.parse_args()
    # ウィンドウを作る前に行わないと効かない
    _taskbar()
    app = QApplication([sys.argv[0]])
    app.setApplicationName("SpriteMaster")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("gui")/"sprite_master.png")))
    # 確認ダイアログのボタンなど、Qt が用意する文言も日本語にする
    translator = QTranslator()
    if translator.load("qtbase_ja", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    # 引数で指定されたプロジェクトを開けなければ、選び直さずに終える
    explicit = bool(args.root or args.target)
    root, values, notice = args.root, None, ""
    if not explicit:
        root = last_root()
    while True:
        if not explicit and not root:
            chosen = choose_root(notice=notice)
            if not chosen:
                return 0
            root, values = chosen
        notice, opened = "", False
        try:
            if not explicit and values is None:
                found = examine(root)
                if found.problem:
                    raise Problem("INVALID_PROJECT" if found.broken else "UNREADABLE_PROJECT", found.problem, 2)
            with Storage(root, fresh=values is not None).editor() as storage:
                if not storage.fresh:
                    remember_root(storage.root)
                window = Window(storage)
                if storage.fresh:
                    window.project.change_settings(values)

                def unhandled(kind, value, trace, bar=window.statusBar()):
                    sys.__excepthook__(kind, value, trace)
                    bar.fail("内部エラー　"+"".join(traceback.format_exception(kind, value, trace)[-2:]).strip())

                sys.excepthook = unhandled
                window.management.restore_tabs()
                if args.target:
                    window.load(args.target)
                window.management.show_window(args.reset_window)
                window.management.recover_project()
                opened = True
                status = app.exec()
                if not window.next_root:
                    return status
                root, values, args.target, explicit = window.next_root, window.next_values, None, False
                window.deleteLater()
        except Exception as exc:
            known = isinstance(exc, (Problem, OSError))
            if explicit and known:
                QMessageBox.warning(None, "プロジェクトを開けません", str(exc))
                return exc.status if isinstance(exc, Problem) else 4
            # 自動で開くプロジェクトの異常で、起動できなくなることを防ぐ
            if explicit or opened and not known:
                raise
            notice = f"プロジェクトを開けませんでした\n{root}\n{exc}"
            # 使用中のものや、一時的に読めないものは残す
            if isinstance(exc, Problem) and not opened and exc.code not in ("SESSION_LOCKED", "UNREADABLE_PROJECT"):
                forget_root(root)
                notice += "\nリストから除きました"
            root, values = None, None
