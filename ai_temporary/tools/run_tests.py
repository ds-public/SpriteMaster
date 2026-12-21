"""全試験を、互いに独立したファイルごとに分けて同時に実行する。

個人設定の保存先は、ai_temporary/tests/conftest.py が試験ごとに分ける。
使い方: python ai_temporary/tools/run_tests.py [--jobs 数] [pytest に渡す引数]
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
# 単独で長くかかるファイル。最後に残って全体を待たせないよう、先に始める
SLOW = ("test_cli.py", "test_p8_cli.py", "test_p7_contract.py", "test_work_gui.py", "test_p1.py", "test_p8_render.py",
        "test_p8_gui.py", "test_colors.py", "test_p2.py", "test_p8_files.py")


def ordered():
    files = sorted((ROOT/"ai_temporary/tests").glob("test_*.py"))
    return sorted(files, key=lambda f: SLOW.index(f.name) if f.name in SLOW else len(SLOW))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--jobs", type=int, default=max(2, min(12, (os.cpu_count() or 2)//2)), help="同時に動かす数（2 以上）")
    args, extra = parser.parse_known_args()
    if args.jobs < 2:
        parser.error("--jobs は 2 以上を指定してください")
    env = dict(os.environ)
    env.setdefault("QT_QPA_PLATFORM", "offscreen")
    start = perf_counter()
    work = Path(tempfile.mkdtemp(prefix="sprite_master_tests_"))

    def run(path):
        command = [sys.executable, "-X", "utf8", "-m", "pytest", str(path), "-q", "-o", f"cache_dir={work/f'cache_{path.stem}'}",
                   f"--basetemp={work/f'tmp_{path.stem}'}", *extra]
        result = subprocess.run(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        text = result.stdout.decode("utf8", "replace")
        (work/f"{path.stem}.log").write_text(text, encoding="utf8")
        return path, result.returncode, text

    failed = False
    with ThreadPoolExecutor(args.jobs) as pool:
        for path, code, text in pool.map(run, ordered()):
            # 5 は、絞り込みで対象の試験がなかったファイル
            if code not in (0, 5):
                failed = True
                print(text)
            print(f"{'OK' if code in (0, 5) else 'NG'}  {(text.strip().splitlines() or ['出力なし'])[-1]}　{path.stem}")
    print(f"所要時間 {perf_counter()-start:.0f} 秒")
    if failed:
        print(f"記録 {work}")
    else:
        shutil.rmtree(work, ignore_errors=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
