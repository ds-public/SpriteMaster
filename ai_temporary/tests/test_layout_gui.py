"""レイアウトの切り替えと、下段の畳み方。"""

import json

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from sprite_master.adapters.storage import Storage
from test_p2 import work
from test_p3_gui import window


def settle():
    for _ in range(3):
        QApplication.processEvents()


def test_fold(work, qtbot):
    """ピクセル編集でだけ、下段を再生バーだけに畳める。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.resize(1600, 900)
        time = win.timeline
        assert win.layout_id == 2 and list(win.layout_buttons) == [2, 3, 4]
        assert not time.fold_button.isVisible()         # 基本姿勢では、いつも再生バーだけにする
        assert win.operate(dict(type="CreateAnimation", animation="Walk", durationFrames=30))
        time.select_animation(time.names.findData("Walk"))
        settle()
        assert win.canvas.isVisible() and time.body.isVisible() and time.fold_button.text() == "▼ 畳む"
        height = win.canvas.height()
        time.fold_button.click()
        settle()
        assert not time.body.isVisible() and time.play.isVisible() and time.fold_button.text() == "▲ 広げる"
        assert win.canvas.height() > height+100
        # アニメ集中では、畳んでいてもタイムラインを出す
        win.layout_mode(3)
        assert time.body.isVisible() and not time.fold_button.isVisible()
        win.layout_mode(2)
        assert not time.body.isVisible()
        time.fold_button.click()
        settle()
        assert time.body.isVisible() and win.canvas.height() == height


def drag(grip, distance):
    """つまみを、下へ distance だけ動かす。"""
    start = QPointF(20, 3)
    for kind, y in ((QEvent.Type.MouseButtonPress, 0), (QEvent.Type.MouseMove, distance), (QEvent.Type.MouseButtonRelease, distance)):
        place = QPointF(500, 500+y)
        grip.event(QMouseEvent(kind, start, place, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    settle()


def test_timeline_height(work, qtbot):
    """高さはレイアウトごとに変えられ、次に開いたときも残る。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.resize(1600, 900)
        time = win.timeline
        assert not time.grip.isVisible()
        assert win.operate(dict(type="CreateAnimation", animation="Walk", durationFrames=30))
        time.select_animation(time.names.findData("Walk"))
        settle()
        first, canvas = time.height(), win.canvas.height()
        assert time.grip.isVisible() and time.grid.verticalHeader().sectionSize(1) == 22 and time.grid.horizontalHeader().height() == 24
        drag(time.grip, -60)
        assert time.height() == first+60 and win.canvas.height() == canvas-60
        # 上下の限りを超えない
        drag(time.grip, 5000)
        assert time.height() == 130
        drag(time.grip, -5000)
        assert time.height() < 800 and win.canvas.height() > 50 and win.height() == 900
        drag(time.grip, time.height()-300)
        assert time.height() == 300
        win.layout_mode(3)
        settle()
        assert time.height() == 260
        win.layout_mode(2)
        win.fold(True)
        assert not time.grip.isVisible()
        win.fold(False)
        settle()
        assert time.height() == 300
        win.management.finish()
        saved = json.loads((work/".SpriteMaster/Settings.json").read_bytes())
        assert saved["timelineHeights"] == {"2": 300}
        again = window(store, qtbot)
        assert again.timeline.heights == {2: 300}
        time.grip.mouseDoubleClickEvent(None)
        settle()
        assert time.height() == first and time.heights == {}


@pytest.mark.parametrize("saved, layout, folded", [
    (dict(layout=1, splits={"1": [240, 500, 500, 300]}), 2, False), (dict(layout=2), 2, False), (dict(layout=3), 3, False),
    (dict(layout=2, folded=True), 2, True), (dict(layout=3, folded=True), 3, True), (dict(layout=[1], folded=1), 2, False)])
def test_saved_layout(work, qtbot, saved, layout, folded):
    """以前の「分割」はピクセル編集で開く。畳んだ記録がなければ、広げて開く。"""
    path = work/".SpriteMaster/Settings.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(saved), encoding="utf-8")
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        assert (win.layout_id, win.folded) == (layout, folded) and "1" not in win.splits
        win.management.finish()
    data = json.loads(path.read_bytes())
    assert (data["layout"], data["folded"]) == (layout, folded) and "1" not in data["splits"]
