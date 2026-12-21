"""編集権と正式データアクセスを別々のバイト範囲で保護する。"""

import os
from contextlib import contextmanager

from ..core.model import Problem
from .workspace import safe


@contextmanager
def lock(root, *, editor=False, write=False, screen=False, work=False):
    path = safe(root, ".SpriteMaster/Session.lock")
    path.parent.mkdir(exist_ok=True)
    # 0 編集権、1 正式データ、2 GUI の起動中、3 作業状態の読み書き
    offset = 0 if editor else 2 if screen else 3 if work else 1
    refuse, exclusive = editor or screen, write or work
    with path.open("a+b") as stream:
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
        yield
