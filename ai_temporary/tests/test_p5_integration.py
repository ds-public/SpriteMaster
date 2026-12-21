"""管理操作と復旧の境界条件。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from sprite_master.adapters import generations as gen
from sprite_master.adapters.storage import Storage
from sprite_master.adapters.transactions import recover
from sprite_master.application.editing import apply
from sprite_master.core.maintenance import OPS, PATH_OPS
from sprite_master.core.model import Problem
from test_p1 import cli
from test_p2 import work, ops
from test_p4 import motion, STROKE
from test_recovery import stop_process


def test_contract(motion):
    store = motion
    root = store.root
    assert cli(root, "validate", "--all")["checkedCount"] == 4
    assert cli(root, "info", "Mini", "--full")["animations"][0]["durationFrames"] == 60
    assert cli(root, "list", "--folder", "Other", "--pattern", "P*")["count"] == 1
    caps = cli(root, "capabilities")
    assert len(set(caps["operations"])) == 111
    for kind in OPS+PATH_OPS:
        with pytest.raises(Problem, match="Operations"):
            apply(store, "Mini", ops(dict(type=kind, invalid=True)), {})
    for flag in ("images", "animations", "references", "palettes"):
        cli(root, "validate", "Mini", "--"+flag)
    (root/"Tree/Tree.json").write_bytes(b"bad")
    (root/"Pair/Pair.json").write_bytes(b"bad")
    result = subprocess.run([sys.executable, str(Path(__file__).parents[2]/"spritemaster.py"),
                             "validate", "--all", "--offset", "2", "--json"], cwd=root, capture_output=True)
    obj = json.loads(result.stdout)
    assert result.returncode == 3 and len(obj["errors"]) == 1
    assert obj["page"] == dict(totalCount=2, returnedCount=0, truncated=True)


def test_rename_continuation(work):
    store = Storage(work)
    rename = dict(type="RenameSprite", newName="Azure", parentFolder="Players")
    with pytest.raises(Problem):
        apply(store, "Mini", ops(rename, dict(STROKE, image="Unknown")), {})
    assert not (work/"Players").exists()
    apply(store, "Mini", ops(rename, STROKE), {})
    assert store.read("Players/Azure").images["Dot"][0, 0, 3] == 128


def test_session(qtbot, work, monkeypatch):
    from test_p3_gui import window
    from sprite_master.gui import management
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        tab = win.session
        tab.change([STROKE], None)
        win.management.tick()
        assert not store.read("Mini").images["Dot"].any()
        assert tab.dirty
        tab.history()
        monkeypatch.setattr(management, "ask", lambda title, w, values: values[0])
        monkeypatch.setattr(win.management, "confirm", lambda msg: None)
        win.management.execute("復旧候補")
        assert tab.dirty and tab.doc.images["Dot"][0, 0, 3] == 128
        assert not store.read("Mini").images["Dot"].any()
        cli(work, "backup", "Mini", status=5)
        cli(work, "duplicate", "Mini", "--to", "Copy", "--dry-run")
        win.management.execute("すべて保存")
        win.close()
    assert store.read("Mini").images["Dot"][0, 0, 3] == 128


WORKER = """
import os,sys
from pathlib import Path
from sprite_master.adapters.transactions import save_files
root=Path(sys.argv[1])
count=0
def stop(phase):
    global count
    if phase==sys.argv[2]:
        count+=1
        if count==int(sys.argv[3]):
            os._exit(71)
save_files(root, {'Mini/Mini.json':None,'Azure/Azure.json':(root/'Mini/Mini.json').read_bytes(),
                  '@settings':b'{"recent":["Azure"]}'}, lambda:None,
           backup=False, move=('Mini','Azure'),checkpoint=stop)
"""


@pytest.mark.parametrize("phase,n", [
    ("Prepared", 1), ("Applying", 1), ("Applied", 1), ("Applied", 2), ("Applied", 3), ("Committed", 1)])
def test_move_restart(work, phase, n):
    stop_process(work, phase, n, WORKER)
    if n == 3:
        stop_process(work, "Restored")
    recover(work)
    recover(work)
    done = phase == "Committed"
    assert (work/"Mini/Mini.json").exists() != done
    assert (work/"Azure/Azure.json").exists() == done
    assert (work/".SpriteMaster/Settings.json").exists() == done


def test_generation_damage(work):
    token = gen.capture(work, "Mini")
    (work/gen.BASE/token/"Data/Mini.json").write_bytes(b"broken")
    with pytest.raises(Problem, match="Mini.json"):
        gen.command(Storage(work), "Mini", "restore", {"id": token, "confirm": True})
    assert Storage(work).read("Mini").nodes


def test_catalog(qtbot, work):
    from test_p3_gui import window
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QLineEdit, QTreeWidget
    with Storage(work).editor() as store:
        win = window(store, qtbot)

        def create():
            modal = QApplication.activeModalWidget()
            parent, name = modal.findChildren(QLineEdit)
            parent.setText("Players")
            name.setText("Blue")
            modal.accept()

        QTimer.singleShot(0, create)
        win.create()
        assert win.session.doc.target == "Players/Blue"

        def choose():
            modal = QApplication.activeModalWidget()
            modal.findChild(QLineEdit).setText("Mini")
            tree = modal.findChild(QTreeWidget)
            tree.setCurrentItem(next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                                     if not tree.topLevelItem(i).isHidden()))
            modal.accept()

        QTimer.singleShot(0, choose)
        win.choose()
        assert win.session.doc.target == "Mini"
        win.layout_mode(3)
        win.close()
        again = window(store, qtbot)
        assert again.layout_id == 3
        again.close()
