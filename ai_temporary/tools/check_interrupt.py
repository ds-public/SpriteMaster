"""専用の Windows コンソール内で出力の中止境界を確認する。"""

import ctypes
import json
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time


def child():
    from sprite_master.adapters import delivery
    from sprite_master.bootstrap import main

    console = ctypes.WinDLL("kernel32", use_last_error=True)
    processes = (ctypes.c_ulong * 2)()
    if console.GetConsoleProcessList(processes, len(processes)) != 1 or processes[0] != console.GetCurrentProcessId():
        raise RuntimeError("専用コンソールを確保できません")
    original = delivery.commit
    phase = sys.argv.pop(1)

    def inject(root, groups, guard, images, progress):
        def tick(step, value):
            if step == phase:
                if not console.GenerateConsoleCtrlEvent(0, 0):
                    raise ctypes.WinError(ctypes.get_last_error())
                time.sleep(.25)
            progress(step, value)
        original(root, groups, guard, images, tick)

    delivery.commit = inject
    raise SystemExit(main())


def check():
    project = Path(__file__).resolve().parents[2]
    # 起動元が Ctrl+C を無視する設定だと子に引き継がれ、通知が届かない。
    ctypes.WinDLL("kernel32").SetConsoleCtrlHandler(None, False)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        shutil.copytree(project/"ai_temporary/tests/Reference/Tree", root/"Tree")
        for phase, expected in [("Ready", 130), ("Applying", 0)]:
            # venv の中継用プロセスを避け、試験プロセスだけに通知する。
            entry = "import site,sys; site.addsitedir(sys.argv.pop(1)); from ai_temporary.tools.check_interrupt import child; child()"
            result = subprocess.run([getattr(sys, "_base_executable", shutil.which("python")), "-S", "-c",
                                     entry, sysconfig.get_path("purelib"), phase,
                                     "export", "Tree", "--root", folder, "--format", "atlas",
                                     "--output", str(root/"Build/Tree"), "--json"], cwd=project,
                                    creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup,
                                    capture_output=True, timeout=30)
            if result.returncode != expected:
                raise RuntimeError((result.returncode, result.stdout, result.stderr))
            assert json.loads(result.stdout)["exitCode"] == expected
            assert (root/"Build/Tree/Tree.json").exists() == (expected == 0)
            print(phase, result.returncode)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        check()
    else:
        child()
