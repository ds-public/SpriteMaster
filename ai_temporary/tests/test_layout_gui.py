"""レイアウトの切り替えと、下段の畳み方。"""

import json

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from sprite_master.adapters.storage import Storage
from sprite_master.gui import timeline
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


def test_event_tip(work, qtbot):
    """アニメーションイベントの説明は、名前と値だけを、同じ時刻の数だけ示す。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        assert win.operate([dict(type="CreateAnimation", animation="Walk", durationFrames=30), *(
            dict(type="AddEvent", animation="Walk", event=dict(frame=8, name=n, value=v)) for n, v in (("足音", "左"), ("着地", "")))])
        win.timeline.select_animation(win.timeline.names.findData("Walk"))
        model = win.timeline.model
        role = Qt.ItemDataRole.ToolTipRole
        assert model.data(model.index(0, 8), role) == "name: 足音\nvalue: 左\n\nname: 着地\nvalue: （なし）"
        assert model.data(model.index(0, 9), role) is None


@pytest.mark.parametrize("prop, key, text", [
    ("position", dict(x=-30.0, y=12.25, ease="InSine"), "位置: X -30　Y 12.25\nEase: InSine"),
    ("position", dict(x=100, y=0), "位置: X 100　Y 0\nEase: Linear"),
    ("rotation", dict(value=-12.5, direction=-1, ease="Step"), "回転: -12.5°\n方向: 右回り\nEase: Step"),
    ("rotation", dict(value=90), "回転: 90°\n方向: 自動\nEase: Linear"),
    ("scale", dict(value=1.0), "拡縮: 1\nEase: Linear"),
    ("size", dict(width=24, height=50), "サイズ: 幅 24　高さ 50\nEase: Step"),
    ("color", dict(value="#80FFFFFF"), "乗算色: #80FFFFFF\nEase: Linear"),
    ("image", dict(value=None), "画像: 画像なし"), ("image", dict(value="Arm"), "画像: Arm"),
    ("visible", dict(value=False), "表示: オフ"), ("flipX", dict(value=True), "左右反転: オン"),
    ("priority", dict(value=10), "優先度: 10")])
def test_key_tip(prop, key, text):
    assert timeline.key_tip(prop, dict(frame=3, **key)) == text


def test_event_list(work, qtbot, monkeypatch):
    """アニメーションイベントの行を選ぶと、右下に全件を並べる。押すと、その時刻へ移る。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        assert win.operate([dict(type="CreateAnimation", animation="Walk", durationFrames=30), *(
            dict(type="AddEvent", animation="Walk", event=dict(frame=f, name=n, value=v))
            for f, n, v in ((20, "着地", ""), (8, "足音", "左"), (8, "砂煙", "")))])
        time = win.timeline
        time.select_animation(time.names.findData("Walk"))
        assert time.events.isHidden() and not time.editor.isHidden()

        def texts():
            return [time.events.item(i).text() for i in range(time.events.count())]

        time.grid.verticalHeader().sectionClicked.emit(0)
        assert not time.events.isHidden() and time.editor.isHidden() and time.add_key.isHidden() and time.remove_keys.isHidden()
        assert texts() == ["8 f　足音　左", "8 f　砂煙", "20 f　着地"] and time.events.currentRow() == -1
        assert time.caption.text() == "アニメーションイベント　3 件" and time.events.item(0).toolTip() == "name: 足音\nvalue: 左"
        for row, frame in ((2, 20), (1, 8)):
            time.events.setCurrentRow(row)
            time.events.itemClicked.emit(time.events.item(row))
            assert win.session.frame == frame and time.events.currentRow() == row
            assert time.grid.currentIndex().row() == 0 and time.grid.currentIndex().column() == frame
        # ダブルクリックは、同じ時刻に複数あっても、その行のイベントを編集する
        answers = {"イベント名（空欄で削除）": "土煙", "値": "", "フレーム": "9"}
        monkeypatch.setattr(timeline, "input_text", lambda label, *_: answers[label])
        monkeypatch.setattr(timeline, "ask", lambda *_: pytest.fail("選び直しを求めない"))
        time.events.itemDoubleClicked.emit(time.events.item(1))
        assert texts() == ["8 f　足音　左", "9 f　土煙", "20 f　着地"]
        # ほかの行を選ぶと、キーの欄に戻る
        time.pick(time.model.index(1, 8))
        assert time.events.isHidden() and not time.editor.isHidden() and not time.add_key.isHidden()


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
