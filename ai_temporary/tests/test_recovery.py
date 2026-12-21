"""制作側 S04。独立したプロセスを終了させて永続化済みの内容だけで再開する。"""

import subprocess
import sys
from pathlib import Path

import pytest

from sprite_master.adapters.transactions import recover, save_files
from sprite_master.core.model import Problem

WORKER = """
import os, sys
from pathlib import Path
from sprite_master.adapters.transactions import save_files, recover

root = Path(sys.argv[1])
stage = sys.argv[2]
count = 0
def stop(phase):
    global count
    if phase == stage:
        count += 1
        if count == int(sys.argv[3]):
            os._exit(71)

if stage == 'Restored':
    recover(root, checkpoint=stop)
else:
    save_files(root, {'A.png':b'new','B.png':b'added','C.png':None},
               lambda: None, backup=False, checkpoint=stop)
"""


def stop_process(root, state, index=1, worker=WORKER):
    result = subprocess.run([sys.executable, "-c", worker, str(root), state, str(index)],
                            cwd=Path(__file__).parents[2], timeout=30)
    assert result.returncode == 71


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "A.png").write_bytes(b"old")
    (tmp_path / "C.png").write_bytes(b"delete")
    return tmp_path


@pytest.mark.parametrize("phase,n", [
    ("Prepared", 1), ("Applying", 1), ("Applied", 1), ("Applied", 2),
    ("Applied", 3), ("Committed", 1),
])
def test_restart(tree, phase, n):
    stop_process(tree, phase, n)
    with pytest.raises(Problem, match="復旧"):
        recover(tree, readonly=True)
    if phase == "Applied" and n == 3:
        stop_process(tree, "Restored")
    recover(tree)
    recover(tree)
    actual = {p.name: p.read_bytes() for p in tree.glob("*.png")}
    if phase == "Committed":
        assert actual == {"A.png": b"new", "B.png": b"added"}
    else:
        assert actual == {"A.png": b"old", "C.png": b"delete"}


@pytest.mark.parametrize("external", [True, False])
def test_stop_if_conflict(tree, external):
    stop_process(tree, "Applied", 3)
    journal = next((tree / ".SpriteMaster/Transactions").iterdir())
    path = tree / "C.png" if external else journal / "Original/C.png"
    path.write_bytes(b"other")
    with pytest.raises(Problem):
        recover(tree)
    assert path.read_bytes() == b"other"
    assert journal.exists() and (tree / "A.png").read_bytes() == b"new"


def test_storage_load(tree):
    # 4096 四方の RGBA と長尺分の記録に相当する保存層の負荷。
    data = bytes(4096 * 4096 * 4)
    timeline = b'[0,1,2,3],\n' * 216000
    changes = {"A.png": data, "keys.json": timeline}
    save_files(tree, changes, lambda: None)
    assert all((tree / name).read_bytes() == raw for name, raw in changes.items())
    assert next((tree / ".SpriteMaster/Backups").glob("*/A.png")).read_bytes() == b"old"


def test_failed_write_rolls_back(tree):
    def interrupt(state):
        if state == "Applied":
            raise OSError("write failed")

    with pytest.raises(OSError):
        save_files(tree, {"A.png": b"new", "B.png": b"added"}, lambda: None, checkpoint=interrupt)
    assert (tree / "A.png").read_bytes() == b"old"
    assert not (tree / "B.png").exists()
    recover(tree, readonly=True)
