"""編集権と正式データアクセスを別々のバイト範囲で保護する。"""

import os
import time
from contextlib import contextmanager
from pathlib import Path

from ..core.model import Problem
from .workspace import safe

# すべてのプロジェクトに共通の情報の置き場所。ツールのフォルダを消せば、一緒に消える
SYSTEM = Path(__file__).resolve().parents[2]/".system"


@contextmanager
def lock(root, *, editor=False, write=False, screen=False, work=False):
    path = safe(root, ".SpriteMaster/Session.lock")
    path.parent.mkdir(exist_ok=True)
    # 0 編集権、1 正式データ、2 GUI の起動中、3 作業状態の読み書き
    offset = 0 if editor else 2 if screen else 3 if work else 1
    with path.open("a+b") as stream:
        hold(stream, offset, editor or screen, write or work)
        yield


def hold(stream, offset, refuse, exclusive):
    """開いたファイルの 1 バイトをロックする。ファイルを閉じると解ける。"""
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes

        class Overlapped(ctypes.Structure):
            _fields_ = [("internal", ctypes.c_size_t * 2), ("offset", ctypes.c_uint64),
                        ("event", wintypes.HANDLE)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
        region = Overlapped(offset=offset)
        # 編集権は即時拒否。正式データの読み取り同士は並行可能。
        flags = 3 if refuse else 2 if exclusive else 0
        if not kernel.LockFileEx(handle, flags, 0, 1, 0, ctypes.byref(region)):
            error = ctypes.get_last_error()
            if error == 33:
                raise Problem("SESSION_LOCKED", "他の編集セッションが使用中です", 5)
            raise ctypes.WinError(error)
    else:
        import fcntl

        mode = fcntl.LOCK_EX | fcntl.LOCK_NB if refuse else fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        try:
            fcntl.lockf(stream, mode, 1, offset)
        except BlockingIOError as exc:
            raise Problem("SESSION_LOCKED", "他の編集セッションが使用中です", 5) from exc


@contextmanager
def output_lock(key):
    """出力先ごとのロック。使い終えたらファイルも消す。"""
    path = SYSTEM/"Locks"/(key+".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    limit = time.monotonic()+1
    while True:
        try:
            stream = path.open("a+b")
        except PermissionError:
            # Windows では、前の利用者が消している途中だと開けない
            if os.name != "nt" or time.monotonic() > limit:
                raise
            time.sleep(.005)
            continue
        try:
            hold(stream, 0, True, True)
            # 開いてからロックするまでに、前の利用者が消した場合は、作り直す（Windows では、開いている間は消せない）
            if os.name == "nt" or path.exists() and os.path.samestat(os.fstat(stream.fileno()), path.stat()):
                break
        except BaseException:
            stream.close()
            raise
        stream.close()
    try:
        yield
    finally:
        if os.name != "nt":
            path.unlink(missing_ok=True)
        stream.close()
        if os.name == "nt":
            try:
                path.unlink()
            except OSError:
                pass                    # 次の利用者が開いている。その利用者が消す
