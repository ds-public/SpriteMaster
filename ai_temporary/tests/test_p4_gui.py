"""G04 と R06b の独立基準。"""

import shutil

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, Qt

from sprite_master.core.motion import evaluate
from sprite_master.core.rendering import draw
from sprite_master.core.scene import Scene
from test_p1 import cli
from test_p2 import work, ops
from test_p3_gui import window
from test_p4 import motion, key, STROKE


def test_g04(qtbot, motion):
    root = motion.root
    shutil.copytree(root/"Mini", root/"Twin/Mini")
    args = "apply", "Twin/Mini", "--input", "-"
    raw = ops(STROKE, key("SetKey", 40, 4))
    plan = cli(root, *args, "--dry-run", raw=raw)
    cli(root, *args, "--expect-revision", plan["revision"],
        "--expect-operation-hash", plan["operationHash"], raw=raw)
    with motion.editor():
        win = window(motion, qtbot)
        panel = win.timeline
        panel.names.setCurrentIndex(1)
        panel.select_animation(1)
        panel.seek(30)
        preview = win.preview
        qtbot.waitUntil(lambda: preview.job is None and preview.cache is not None)
        assert preview.cache[1].doc.nodes["Dot"]["position"]["x"] == 0
        panel.seek(40)
        panel.editor.numbers["position", "x"].setValue(4)
        panel.run("write")
        panel.seek(30)
        assert win.session.pose().nodes["Dot"]["position"]["x"] == 2
        qtbot.waitUntil(lambda: preview.job is None and preview.cache is not None)
        assert preview.cache[1].doc.nodes["Dot"]["position"]["x"] == 2
        cached = preview.cache[2]
        preview.request()
        assert preview.job is None and preview.cache[2] is cached
        np.testing.assert_array_equal(cached, preview.frame())
        win.pick("#80FF0000")
        win.canvas.size_px = 7
        qtbot.mouseClick(win.canvas, Qt.MouseButton.LeftButton, pos=win.canvas.area().topLeft()+QPoint(2, 2))
        assert win.save()
        assert win.load("Twin/Mini")
        assert win.session.doc.animations == motion.read("Mini").animations
        win.close()
    expected = np.zeros((8, 16, 4), np.uint8)
    expected[:4, 2:6] = [255, 0, 0, 128]
    for target in ("Mini", "Twin/Mini"):
        doc = evaluate(motion.read(target), "Motion", 30)
        scene = Scene(doc, 16, 8)
        for band in (1, 8, 128):
            for linear in (True, False):
                np.testing.assert_array_equal(draw(scene, linear=linear, band=band), expected)
    cli(root, "render", "Mini", "--screen", "16x8", "--animation", "Motion", "--frame", "30",
        "--background", "transparent", "--output", "out.png")
    with Image.open(root/"out.png") as image:
        np.testing.assert_array_equal(np.asarray(image), expected)
