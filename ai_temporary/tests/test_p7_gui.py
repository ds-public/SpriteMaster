"""実ウィンドウでの一括選択と最終プレビューの測定。"""

import os
from statistics import median
from time import perf_counter

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QColor, QImage, QWheelEvent
from PySide6.QtWidgets import QApplication

from sprite_master.adapters.storage import Storage
from sprite_master.gui.output import Options
from test_p2 import FRONT, work
from test_p3_gui import window


def test_batch_folders(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        dialog = Options(win, win.session.doc, targets=["Players/A", "Players/B", "Enemies/A"])
        assert not dialog.flat.isEnabled()
        branch = dialog.choices.topLevelItem(1)
        branch.setCheckState(0, Qt.CheckState.Unchecked)
        assert dialog.options()["select"] == ["Enemies/A"]
        assert dialog.flat.isEnabled()
        dialog.folder.setCurrentText("Players")
        assert dialog.options()["select"] == ["A", "B"]
        dialog.leaves["A"].setCheckState(0, Qt.CheckState.Unchecked)
        assert dialog.options()["select"] == ["B"]


def test_preview_latency(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        assert win.load("Tree")
        win.resize(1600, 900)
        QApplication.processEvents()
        p = win.preview
        qtbot.waitUntil(lambda: p.job is None and p.cache is not None)
        samples = []
        for i in range(101):
            start = perf_counter()
            win.opacity.setValue(.2 if i % 2 else .8)
            deadline = start+5
            while p.job is not None and perf_counter() < deadline:
                QApplication.processEvents()
                qtbot.wait(1)
            assert p.job is None and p.cache[0] == p.serial
            assert p.cache_input[2]["opacity"] == win.opacity.value()
            p.repaint()
            samples.append((perf_counter()-start)*1000)
        times = sorted(samples[1:])
        print("client", win.size(), "preview", p.size(), "dpr", p.devicePixelRatioF(),
              "screen", win.screen().size(), "ms first/median/p95/max",
              *(round(x, 2) for x in (samples[0], median(times), times[94], times[-1])))
        if os.getenv("SPRITEMASTER_RELEASE_TIMING") == "1":
            assert (win.width(), win.height()) == (1600, 900)
            assert samples[0] <= 100 and median(times) <= 50 and times[94] <= 75 and times[-1] <= 150


def test_menu_commands(work, qtbot, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    with Storage(work).editor() as store:
        win = window(store, qtbot)
        menu = {a.text(): a.menu() for a in win.menuBar().actions()}
        view = {a.text(): a for a in menu["表示"].actions()}
        assert "コピー" in {a.text() for a in menu["編集"].actions()}
        assert win.preview.transparent
        view["透明部分も選択"].trigger()
        assert not win.preview.transparent
        view["プレビューグリッド"].menu().actions()[2].trigger()
        assert win.preview.grid == 16
        monkeypatch.setattr(QInputDialog, "getInt", lambda *a: (10, True))
        before = win.preview.frame()
        view["安全領域…"].trigger()
        assert win.preview.safe_margin == 10
        assert (win.preview.frame() == before).all()
        win.layout_mode(3)
        view["配置初期化"].trigger()
        assert win.layout_id == 1 and not win.session.dirty


def test_preview_grid_and_double_click(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        assert win.load("Tree")
        p = win.preview
        assert p.grid == 8
        qtbot.waitUntil(lambda: p.job is None and p.cache is not None)
        p.zoom = p.session.preview_zoom = 2
        p.zoomed.emit(p.zoom)
        p.zoom_to("center")

        image = QImage(p.size(), QImage.Format.Format_RGB32)
        p.render(image)
        w, h = p.canvas_size()
        center = p.screen((w/2, h/2)).toPoint()
        axis, line, gap = (image.pixelColor(center.x()+dx, 10) for dx in (0, 16, 17))
        assert axis.lightness() > line.lightness() > gap.lightness()
        assert image.pixelColor(10, center.y()) == axis

        p.bars[0].setValue(p.bars[0].minimum())
        p.bars[1].setValue(p.bars[1].maximum())
        corner = p.offset_x, p.offset_y
        occupied = p.screen((1, 1)).toPoint()
        assert p.hits(occupied)
        qtbot.mouseDClick(p, Qt.MouseButton.LeftButton, pos=occupied)
        qtbot.mouseRelease(p, Qt.MouseButton.LeftButton, pos=occupied)
        assert (p.zoom, p.offset_x, p.offset_y) == (2, *corner)

        empty = QPoint(p.width()//2, p.height()//2)
        assert not p.hits(empty)
        qtbot.mouseDClick(p, Qt.MouseButton.LeftButton, pos=empty)
        qtbot.mouseRelease(p, Qt.MouseButton.LeftButton, pos=empty)
        assert p.zoom == p.session.preview_zoom == 1
        center = p.screen((w/2, h/2))
        assert abs(center.x()-p.width()/2) <= .5 and abs(center.y()-p.height()/2) <= .5
        assert not p.session.dirty


def test_preview_cycles_through_transparent_rectangles(work, qtbot):
    Image.new("RGBA", (8, 8)).save(work / "Tree" / "Elements" / "Head.png")
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        assert win.load("Tree")
        p = win.preview
        qtbot.waitUntil(lambda: p.job is None and p.cache is not None)
        p.bars[0].setValue(p.bars[0].minimum())
        p.bars[1].setValue(p.bars[1].maximum())
        assert p.cache[1].hit(1, 1) == FRONT[1:]
        point = p.screen((1, 1)).toPoint()
        for key in [*FRONT, FRONT[0]]:
            qtbot.mouseClick(p, Qt.MouseButton.LeftButton, pos=point)
            assert win.session.selected == key
        other = p.screen((24, 1)).toPoint()
        qtbot.mouseMove(p, other)
        qtbot.mouseClick(p, Qt.MouseButton.LeftButton, pos=other)
        assert win.session.selected == FRONT[1]


def test_preview_zoom_limits(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        p = win.preview
        for saved, expected, delta in ((.125, .25, -120), (64, 16, 120)):
            win.session.preview_zoom = saved
            p.attach(win.session)
            assert p.zoom == expected
            point = p.rect().center()
            wheel = QWheelEvent(point, p.mapToGlobal(point), QPoint(), QPoint(0, delta),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(p, wheel)
            assert p.zoom == expected

        for size, expected in ((1, 16), (4096, .25)):
            assert win.operate(dict(type="SetElement", elementId="Dot",
                                    values=dict(size=dict(width=size, height=size))))
            for target in ("image", "selection"):
                p.zoom_to(target)
                assert p.zoom == expected


def test_preview_zoom_picker_and_scroll_axes(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        p = win.preview
        p.setFixedSize(440, 340)
        QApplication.processEvents()
        picker = win.preview_zoom_picker
        assert picker.itemText(0) == "25%" and picker.itemText(picker.count()-1) == "1600%"
        qtbot.mouseClick(picker, Qt.MouseButton.LeftButton)
        qtbot.keyClick(picker, Qt.Key.Key_Home)
        qtbot.keyClick(picker, Qt.Key.Key_Enter)
        assert p.zoom == .25 and picker.currentText() == "25%"
        horizontal, vertical = p.bars
        assert horizontal.isVisible() and not vertical.isVisible()
        assert (horizontal.minimum(), horizontal.maximum()) == (0, 40)
        assert p.canvas_rect().top() == 35

        horizontal.setValue(0)
        image = QImage(p.size(), QImage.Format.Format_RGB32)
        p.render(image)
        assert image.pixelColor(0, 100) == image.pixelColor(100, 35) == QColor("white")
        start = p.rect().center()
        qtbot.mousePress(p, Qt.MouseButton.RightButton, pos=start)
        qtbot.mouseRelease(p, Qt.MouseButton.RightButton, pos=start-QPoint(100, 50))
        assert horizontal.value() == 40 and p.canvas_rect().top() == 35
        assert p.canvas_rect().right() == p.width()

        p.setFixedSize(520, 240)
        QApplication.processEvents()
        assert vertical.isVisible() and not horizontal.isVisible()
        assert (vertical.minimum(), vertical.maximum()) == (0, 30)
        assert p.canvas_rect().left() == 20


def test_integer_transform_snap(work, qtbot, monkeypatch):
    settings = str(work / "personal.ini")
    monkeypatch.setattr("sprite_master.gui.tools.QSettings",
                        lambda *_: QSettings(settings, QSettings.Format.IniFormat))
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        panel = win.inspector
        assert panel.integer_snap.isChecked() and win.preview.integer_snap
        panel.integer_snap.click()
        reopened = window(store, qtbot)
        assert not reopened.inspector.integer_snap.isChecked() and not reopened.preview.integer_snap
        reopened.inspector.integer_snap.click()
        win = window(store, qtbot)
        panel = win.inspector
        assert panel.integer_snap.isChecked() and win.preview.integer_snap
        assert not win.session.dirty
        for name, axis, value in (("position", "x", -1.5), ("size", "width", 9.5),
                                  ("rotation", None, 12.5), ("scale", None, 1.25)):
            panel.fields[name, axis].setValue(value)
            panel.commit()
        key = win.session.selected
        element = win.session.doc.nodes[key]
        assert element["position"]["x"] == -2
        assert element["size"]["width"] == 10
        assert element["rotation"] == 13
        assert element["scale"] == 1.25
        win.preview.press = QPointF(10, 10), key, False
        win.preview.zoom = 3
        win.preview.drag(QPointF(30, 10))
        assert win.session.pending.nodes[key]["position"]["x"] == 5
