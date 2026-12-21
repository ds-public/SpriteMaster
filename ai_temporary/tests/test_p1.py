"""実際の CLI プロセスと GUI を隔離した二つのプロジェクトフォルダで照合する。"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from sprite_master.adapters.storage import Storage
from sprite_master.adapters.workspace import checked
from sprite_master.application.editing import open_session, save_session
from sprite_master.core.model import Problem
from sprite_master.core.rendering import render

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "ai_temporary/tests/Reference/Mini"
RED = "#FFFF0000"
EXPECTED = bytes(17 * 4) + bytes.fromhex("FF0000FF") + bytes(46 * 4)


def operation(**extra):
    op = dict(type="SetPixel", image="Dot", x=1, y=2, color=RED)
    op.update(extra)
    return json.dumps(dict(type="Operations", formatVersion=2, operations=[op])).encode()


def cli(root, *args, raw=b"", status=0):
    result = subprocess.run(
        [sys.executable, str(ROOT / "spritemaster.py"), *args, "--json"], input=raw,
        capture_output=True, cwd=root, timeout=30,
    )
    assert result.returncode == status, (result.stderr, result.stdout)
    answer = checked(result.stdout, "CommandResult")
    assert answer["exitCode"] == status and answer["success"] == (status == 0)
    return answer["data"]


@pytest.fixture
def root(tmp_path):
    tree = tmp_path / "制作 A"
    shutil.copytree(SOURCE, tree / "Mini")
    return tree


def test_interchange(root, qtbot):
    from PySide6.QtCore import QPoint, Qt
    from sprite_master.gui.window import Window
    b = root.parent / "制作 B"
    shutil.copytree(root, b)
    button = Qt.MouseButton.LeftButton
    args = ("apply", "Mini", "--input", "-")
    query = ("pixels", "Mini", "--image", "Dot", "--point", "1,2")
    with Storage(root).editor() as storage:
        win = Window(storage)
        qtbot.addWidget(win, before_close_func=lambda w: setattr(w, "session", None))
        assert win.load("Mini")
        win.show()
        qtbot.waitUntil(win.isVisible)
        qtbot.waitUntil(win.isActiveWindow)
        canvas = win.canvas
        pos = canvas.area().topLeft() + QPoint(canvas.zoom + 2, 2 * canvas.zoom + 2)
        qtbot.mousePress(canvas, button, pos=pos)
        assert canvas.frame().tobytes() == EXPECTED
        qtbot.keyClick(win, Qt.Key.Key_Escape)
        qtbot.mouseRelease(canvas, button, pos=pos)
        assert not win.session.dirty and not win.session.undo_stack
        qtbot.mouseClick(canvas, button, pos=pos)
        assert win.tabs.tabText(0).endswith("*")
        win.buttons["元に戻す"].click()
        assert not win.session.dirty and canvas.frame().tobytes() == bytes(256)
        win.buttons["やり直し"].click()
        qtbot.mouseClick(canvas, button, pos=pos)
        assert len(win.session.undo_stack) == 1
        screen = win.preview.frame()
        assert screen[-8:, :8].tobytes() == EXPECTED and np.count_nonzero(screen) == 2
        assert cli(root, *query)["color"] == "#00000000"
        assert cli(root, *args, raw=operation(), status=5)["committed"] is False
        assert cli(root, *args, "--dry-run", raw=operation())["changedPixels"] == 1
        win.buttons["保存"].click()
        assert not win.session.dirty and cli(root, *query)["color"] == RED
        output = root.parent / "result.png"
        cli(root, "render", "Mini", "--screen", "8x8", "--background", "transparent",
            "--scale", "1", "--filter", "nearest", "--pixel-snap", "on", "--output", str(output))
        with Image.open(output) as image:
            assert image.tobytes() == EXPECTED
        win.close()

    png = b / "Mini/Elements/Dot.png"
    initial = png.stat().st_mtime_ns
    plan = cli(b, *args, "--dry-run", raw=operation())
    assert plan["changed"] and not plan["committed"] and plan["changedPixels"] == 1
    assert png.stat().st_mtime_ns == initial and not (b / ".SpriteMaster/Backups").exists()
    hashes = ("--expect-revision", plan["revision"], "--expect-operation-hash", plan["operationHash"])
    cli(b, *args, *hashes, raw=operation(x=2), status=6)
    result = cli(b, *args, *hashes, raw=operation())
    assert result["committed"] and result["modifiedFiles"] == ["Mini/Elements/Dot.png"]
    assert result["revision"] == cli(b, "info", "Mini")["revision"]
    stamp = png.stat().st_mtime_ns
    cli(b, *args, *hashes, "--confirm", raw=operation(), status=6)
    noop = cli(b, *args, "--expect-revision", result["revision"], raw=operation())
    assert not noop["changed"] and not noop["committed"] and noop["changedPixels"] == 0
    assert noop["revision"] == result["revision"] and stamp == png.stat().st_mtime_ns
    with Storage(b).editor() as storage:
        win = Window(storage)
        qtbot.addWidget(win)
        assert win.load("Mini")
        win.show()
        assert win.canvas.frame().tobytes() == EXPECTED
        assert win.preview.frame()[-8:, :8].tobytes() == EXPECTED
        win.close()
    for directory in (root, b):
        assert (directory / "Mini/Mini.json").read_bytes() == (SOURCE / "Mini.json").read_bytes()
        with Image.open(directory / "Mini/Elements/Dot.png") as image:
            assert image.tobytes() == EXPECTED


def test_contract(root):
    shutil.copytree(SOURCE, root / "Players/Mini")
    assert [i["path"] for i in cli(root, "list")["items"]] == ["Mini", "Players/Mini"]
    assert cli(root, "validate", "Mini")["checkedCount"] == 1
    assert cli(root, "info", "Players/Mini")["imageCount"] == 1
    assert cli(root, "pixels", "Mini", "--image", "Dot")["rgba"] == [["#00000000"] * 8] * 8
    caps = cli(root, "capabilities")
    assert "SetPixel" in caps["operations"] and len(caps["commands"]) == 33
    for args in [("capabilities", "--input"), ("list", "extra"), ("info", "../Mini"),
                 ("pixels", "Mini"), ("render", "Mini", "--output", "bad.png", "--filter", "unknown")]:
        cli(root, *args, status=2)
    for flag in ("blend", "mirrorX", "mirrorY"):
        cli(root, "apply", "Mini", "--input", "-", raw=operation(**{flag: "invalid"}), status=3)
    (root / "Mini/Elements/Dot.png").unlink()
    cli(root, "validate", "Mini", status=3)
    cli(root, "validate", "Mini", "--schema-only")


def test_external(root):
    with Storage(root).editor() as storage:
        s = open_session(storage, "Mini")
        s.stage(1, 2, RED)
        s.commit()
        path = root / "Mini/Mini.json"
        path.write_bytes(path.read_bytes() + b" ")
        with pytest.raises(Problem) as exc:
            save_session(storage, s)
        assert exc.value.status == 6 and s.dirty
    assert (root / "Mini/Elements/Dot.png").read_bytes() == (SOURCE / "Elements/Dot.png").read_bytes()


def test_locked(root):
    path = root / "Mini/Editor.json"
    path.write_bytes(b'{"type":"Editor","formatVersion":1,"locks":{"images":["Dot"]}}')
    cli(root, "apply", "Mini", "--input", "-", raw=operation(), status=5)
    path.write_bytes(b"{")
    cli(root, "apply", "Mini", "--input", "-", raw=operation(), status=3)
    assert path.read_bytes() == b"{"
    with Storage(root).editor() as storage:
        session = open_session(storage, "Mini")
        assert session.base.readonly == "INVALID_EDITOR"
        with pytest.raises(Problem):
            session.stage(0, 0, RED)


def test_read_waits_for_save(root):
    # 子プロセスがロック直前まで進んでから、反映中の読取が止まることを検査する。
    worker = """
import sys
from sprite_master.adapters.storage import Storage
store = Storage(sys.argv[1])
print('ready', flush=True)
with store.access():
    print(store.read('Mini').images['Dot'][2,1].tobytes().hex())
"""
    storage = Storage(root)
    with storage.editor():
        session = open_session(storage, "Mini")
        session.stage(1, 2, RED)
        session.commit()
        with storage.access(write=True, owned=True):
            proc = subprocess.Popen([sys.executable, "-c", worker, str(root)],
                                    stdout=subprocess.PIPE, cwd=ROOT, text=True)
            assert proc.stdout.readline().strip() == "ready"
            with pytest.raises(subprocess.TimeoutExpired):
                proc.wait(timeout=0.3)
            storage.persist(session)
        assert proc.communicate(timeout=10)[0].strip() == "ff0000ff"
        assert proc.returncode == 0


def test_preflight(root):
    path = root / "Mini/Mini.json"
    data = json.loads(path.read_bytes())
    data["elements"][0]["parentId"] = "Absent"
    path.write_text(json.dumps(data), encoding="utf-8")
    original = path.read_bytes()
    cli(root, "apply", "Mini", "--input", "-", raw=operation(), status=3)
    assert original == path.read_bytes()
    path.write_bytes(SOURCE.joinpath("Mini.json").read_bytes())
    png = root / "Mini/Elements/Dot.png"
    Image.new("RGBA", (8, 9)).save(png)
    cli(root, "validate", "Mini", status=3)
    path.write_bytes(b"{")
    cli(root, "validate", "Mini", status=3)


def test_transparent_and_bounds(root):
    args = ("apply", "Mini", "--input", "-")
    assert not cli(root, *args, raw=operation(x=-1))["changed"]
    cli(root, *args, "--no-backup", raw=operation(color="#00123456"))
    assert not (root / ".SpriteMaster/Backups").exists()
    assert cli(root, "pixels", "Mini", "--image", "Dot", "--point", "1,2")["color"] == "#00123456"


def test_screen():
    pixels = np.frombuffer(EXPECTED, dtype=np.uint8).reshape(8, 8, 4).copy()
    pixels[0, 0, 0] = 127
    assert render(pixels, 8, 8, 8).tobytes() == EXPECTED
    assert not render(pixels, 4, 5, 8).any()
    assert pixels[0, 0, 0] == 127
