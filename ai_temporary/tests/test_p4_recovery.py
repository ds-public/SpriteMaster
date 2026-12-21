"""アニメーションの改名と原画の同時更新を途中で停止する。"""

import pytest

from sprite_master.adapters.transactions import recover
from sprite_master.core.model import Problem
from test_recovery import WORKER, stop_process
from test_p2 import work
from test_p4 import motion


@pytest.mark.parametrize("phase,index,conflict", [
    ("Prepared", 1, None), ("Applying", 1, None), ("Applied", 1, None),
    ("Applied", 2, None), ("Applied", 3, None), ("Committed", 1, None),
    ("Applied", 3, "external"), ("Applied", 3, "backup"),
])
def test_animation_restart(motion, phase, index, conflict):
    root = motion.root
    old = "Mini/Animations/Motion.json"
    new = "Mini/Animations/Run.json"
    img = "Mini/Elements/Dot.png"
    original = (root/old).read_bytes()
    pixels = (root/img).read_bytes()
    worker = WORKER.split("    save_files(root")[0] + f"""
    save_files(root, {{'{old}':None, '{new}':(root/'{old}').read_bytes(), '{img}':b'changed'}},
               lambda: None, backup=False, checkpoint=stop)
"""
    stop_process(root, phase, index, worker)
    if conflict:
        journal = next((root/".SpriteMaster/Transactions").iterdir())
        file = root/new if conflict == "external" else journal/"Original"/old
        assert file.exists()
        file.write_bytes(b"other")
        with pytest.raises(Problem):
            recover(root)
        assert file.read_bytes() == b"other" and journal.exists()
        return
    if phase == "Applied" and index == 3:
        stop_process(root, "Restored")
    recover(root)
    recover(root)
    done = phase == "Committed"
    assert (root/(new if done else old)).read_bytes() == original
    assert not (root/(old if done else new)).exists()
    assert (root/img).read_bytes() == (b"changed" if done else pixels)
