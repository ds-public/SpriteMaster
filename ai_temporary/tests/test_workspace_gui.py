"""表示の復元と編集を伴わない操作の回帰試験。"""

import json
from pathlib import Path
import shutil

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication

from sprite_master.adapters.storage import Storage
from sprite_master.gui.window import Window


def test_window_recovery(tmp_path, qtbot):
    folder = tmp_path/".SpriteMaster"
    folder.mkdir()
    path = folder/"Settings.json"
    path.write_text(json.dumps(dict(layout=3, size=[1600, 900], position=[-32000, -32000],
                                    grid=16, maximized=False)))
    with Storage(tmp_path).editor() as db:
        for reset in (False, True):
            win = Window(db)
            qtbot.addWidget(win)
            if reset:
                win.resize(1000, 650)
            win.management.show_window(reset)
            qtbot.waitUntil(win.isVisible)
            area = QApplication.primaryScreen().availableGeometry()
            assert win.isMaximized() or area.contains(win.frameGeometry())
            assert win.layout_id == 3 and win.canvas.grid == 16
            if area.width() < 1600 or area.height() < 900:
                assert win.isMaximized()
            elif reset and not win.isMaximized():
                assert win.size().toTuple() == (1600, 900)
            win.close()
            data = json.loads(path.read_bytes())
            assert data["position"] != [-32000, -32000] and "maximized" in data


def test_character_workspace(tmp_path, qtbot):
    samples = Path(__file__).resolve().parents[2]/"Samples"/"Standard"
    for name in ("Character", "Palettes"):
        shutil.copytree(samples/name, tmp_path/name)
    with Storage(tmp_path).editor() as db:
        win = Window(db)
        qtbot.addWidget(win)
        assert win.load("Character")
        win.resize(1280, 650)
        win.show()
        qtbot.waitUntil(win.isVisible)
        assert win.animations.count() == 5 and win.image_list.count() == 8
        assert win.timeline.empty.isVisible() and not win.timeline.play.isVisible()
        assert win.inspector.fields["scale", None].text() == "1.0"
        assert win.inspector.fields["rotation", None].text() == "0°"
        win.search.setText("eye")
        root = win.tree.topLevelItem(0)
        assert not root.isHidden() and root.child(1).isHidden()
        win.search.clear()
        for i in range(9):
            win.tools.buttons.button(i).click()
            assert win.canvas.tool == win.tools.itemData(i)
        qtbot.mouseClick(win.colors_grid, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
        assert win.canvas.pen == "#00000000"
        for i in (2, 3, 2):
            win.layout_buttons[i].click()
            assert win.layout_id == i and sum(b.isChecked() for b in win.layout_buttons.values()) == 1
        for name in ("Idle", "Attack", "Jump", "Walk"):
            win.timeline.select_animation(win.timeline.names.findData(name))
            assert win.timeline.play.isVisible() and not win.timeline.empty.isVisible()
            assert win.minimumSizeHint().height() <= 650
            win.timeline.seek(12)
            assert win.preview.frame().size
        win.timeline.select_animation(0)
        p = win.preview
        size = p.inputs()[1]
        p.zoom_to("selection")
        assert p.zoom > 1
        selected_zoom = p.zoom
        p.zoom_to("image")
        assert p.zoom < selected_zoom
        p.zoom_to(1)
        centered = round((size[0]-p.width())/2), round((size[1]-p.height())/2)
        assert p.zoom == 1 and (p.offset_x, p.offset_y) == centered
        p.setFocus()
        qtbot.keyPress(p, Qt.Key.Key_Space)
        qtbot.mousePress(p, Qt.MouseButton.LeftButton, pos=QPoint(50, 50))
        qtbot.mouseRelease(p, Qt.MouseButton.LeftButton, pos=QPoint(75, 80))
        qtbot.keyRelease(p, Qt.Key.Key_Space)
        assert (p.offset_x, p.offset_y) == (centered[0]-25, centered[1]-30)
        p.zoom_to("center")
        assert (p.offset_x, p.offset_y) == centered and size == p.inputs()[1]
        assert not win.session.dirty
        win.close()
