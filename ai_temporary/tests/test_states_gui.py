"""アニメーションステート群の編集と再生の画面。documents/15-AnimationStates.md の第 7、8 節。"""

from dataclasses import replace
import json

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPointF, QRectF, Qt
from PySide6.QtGui import QDropEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLabel, QLineEdit, QPushButton, QWidget

from sprite_master.adapters.storage import Storage
from sprite_master.gui import states as states_module, timeline as timeline_module, tips as tips_module
from sprite_master.gui.behaviors import Number
from sprite_master.gui.state_graph import HEIGHT, MIME, WIDTH, Graph
from sprite_master.gui.state_time import BAND, HANDLE, LOW
from test_p2 import work
from test_p3_gui import window
from test_tips_gui import missing


def motion(name, end, *events):
    return [dict(type="CreateAnimation", animation=name, durationFrames=end),
            dict(type="SetKey", animation=name, elementId="Dot", property="position", key=dict(frame=0, x=0, y=0, ease="Linear")),
            dict(type="SetKey", animation=name, elementId="Dot", property="position", key=dict(frame=end, x=end, y=0, ease="Linear")),
            *(dict(type="AddEvent", animation=name, event=dict(frame=f, name=n, value="")) for f, n in events)]


@pytest.fixture
def win(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        assert win.operate([*motion("Idle", 60), *motion("Walk", 40), *motion("Jump", 48, (12, "Up"), (42, "Land")), *motion("Attack", 30)])
        win.store = store
        yield win
        win.states.stop()


@pytest.fixture
def page(win):
    win.layout_mode(4)
    assert win.operate(dict(type="CreateStateGroup", group=dict(id="Game")))
    win.states.graph.fit_now()
    return win.states


def row(page):
    return page.row


def group(page):
    return page.doc.groups[0]


def drop(page, name, x, y):
    data = QMimeData()
    data.setData(MIME, name.encode())
    page.graph.dropEvent(QDropEvent(QPointF(x, y), Qt.DropAction.CopyAction, data, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))


def at(page, name, dx=WIDTH/2, dy=HEIGHT/2):
    """ステートの左上から (dx, dy) の、画面の位置。"""
    graph = page.graph
    return (graph.nodes()[name].topLeft()+QPointF(dx, dy))*graph.scale+graph.origin


def drag(qtbot, page, start, end):
    graph, points = page.graph, [start+(end-start)*n/4 for n in range(5)]
    qtbot.mousePress(graph, Qt.MouseButton.LeftButton, pos=points[0].toPoint())
    for point in points[1:]:
        qtbot.mouseMove(graph, point.toPoint())
        # offscreen では、押したままの移動が届かないことがある
        graph.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, point, graph.mapToGlobal(point), Qt.MouseButton.NoButton,
                                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    qtbot.mouseRelease(graph, Qt.MouseButton.LeftButton, pos=points[-1].toPoint())


def press(page, text):
    next(b for b in page.form.widget().findChildren(QPushButton) if b.text() == text).click()


def pick(page, value, current):
    """設定欄の、current を示している選択欄で value を選ぶ。"""
    box = next(b for b in page.form.widget().findChildren(QComboBox) if b.currentText() == current)
    box.setCurrentIndex(box.findText(value))
    box.activated.emit(box.currentIndex())


def spin(page):
    return page.form.widget().findChildren(Number)


def answer(monkeypatch, *values):
    replies = iter(values)
    monkeypatch.setattr(states_module.States, "ask_names", lambda *_, **__: next(replies))


def build(page):
    """仕様書 第 6.1 節の図のうち、待機、歩き、ジャンプを作る。"""
    assert page.window.operate([
        *(dict(type="SetParameter", groupId="Game", parameter=p) for p in (
            dict(id="Walking", type="Bool"), dict(id="Speed", type="Number"), dict(id="Jump", type="Trigger", holdFrames=10))),
        dict(type="SetState", groupId="Game", layer=0, state=dict(id="Idle", animation="Idle", loop=True, x=0, y=0)),
        dict(type="SetState", groupId="Game", layer=0, state=dict(id="Walk", animation="Walk", loop=True, x=300, y=0)),
        dict(type="SetState", groupId="Game", layer=0, state=dict(id="Jump", animation="Jump", x=300, y=200)),
        *(dict(type="AddTransition", groupId="Game", transition=t) for t in (
            {"from": "Idle", "to": "Walk", "blend": 8, "conditions": [dict(parameter="Walking", value=True)]},
            {"from": "Walk", "to": "Idle", "blend": 8, "conditions": [dict(parameter="Walking", value=False)]},
            {"from": "Idle", "to": "Jump", "blend": 4, "conditions": [dict(parameter="Jump")]},
            {"from": "Jump", "to": "Idle", "when": "End"}))])
    page.graph.fit_now()


def test_parameter_fields_fit(page, qtbot):
    """変数の値を変える部品が、一覧の幅に収まり、隠れない。"""
    build(page)
    page.window.resize(1600, 900)
    qtbot.wait(50)
    for key in ("Walking", "Speed", "Jump"):
        control = page.controls[key]
        body = control.parentWidget()
        name = body.layout().itemAt(0).widget()
        assert control.width() >= control.minimumWidth() and body.rect().contains(control.geometry()), key
        assert control.visibleRegion().boundingRect().width() == control.width(), key
        assert name.width() >= 40 and not name.geometry().intersects(control.geometry()), key
    # 遷移の条件の、比べる数値も隠れない
    assert page.window.operate(dict(type="UpdateTransition", groupId="Game", layer=0, index=0, values=dict(
        conditions=[dict(parameter="Speed", compare="Greater", value=1.5)])))
    page.choose_transition(0)
    qtbot.wait(50)
    value = next(f for f in spin(page) if f.value() == 1.5)
    body = value.parentWidget()
    assert value.visibleRegion().boundingRect().width() == value.width() and body.rect().contains(value.geometry())
    others = [body.layout().itemAt(i).widget() for i in range(body.layout().count())]
    assert not any(value.geometry().intersects(w.geometry()) for w in others if w is not value)


def test_switch_layout(win, qtbot):
    page = win.states
    assert not page.graph_pane.isVisible() and page.box.isVisible()
    win.layout_mode(2)
    win.layout_actions[4].trigger()
    assert win.layout_id == 4 and [i for i, b in win.layout_buttons.items() if b.isChecked()] == [4]
    assert page.graph_pane.isVisible() and page.side.isVisible() and page.parameters_box.isVisible()
    assert not win.timeline.isVisible() and not win.canvas.isVisible() and not win.preview.isVisible()
    assert "グループを作成" in page.graph.hint
    # アニメーションを選ぶと、元のレイアウトで開く
    win.animations.itemClicked.emit(win.animations.item(2))
    assert win.layout_id == 2 and win.session.animation and win.canvas.isVisible() and not page.graph_pane.isVisible()
    win.layout_mode(4)
    for i in (2, 3):
        win.layout_mode(i)
        assert win.layout_id == i and not page.parameters_box.isVisible() and win.parts_box.isVisible()
        win.layout_mode(4)
    assert len(win.split_sizes()) == 4
    win.management.finish()
    saved = win.management.preferences()
    assert saved["layout"] == 3 and all(len(v) == 4 for v in saved["splits"].values())


def test_right_button(page, win, qtbot, monkeypatch):
    """右ドラッグで表示位置を動かす。動かさずに離したときだけ、メニューを開く。"""
    build(page)
    graph, menus = page.graph, []
    monkeypatch.setattr(graph, "show_menu", lambda point, place: menus.append(graph.menu(graph.scene(point))))

    def send(kind, x, y, button=Qt.MouseButton.RightButton):
        point = QPointF(x, y)
        graph.event(QMouseEvent(kind, point, graph.mapToGlobal(point), button, button, Qt.KeyboardModifier.NoModifier))

    press, move, release = QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease
    before, spot = QPointF(graph.origin), graph.nodes()["Idle"].center()*graph.scale+graph.origin
    x, y = spot.x(), spot.y()
    send(press, x, y)
    send(move, x+5, y+5)
    assert graph.origin == before and not menus
    send(release, x+5, y+5)
    assert len(menus) == 1 and page.view["choice"] == ("state", "Idle")
    # ステートの上から始めても動かせる。元の位置へ戻してから離しても、メニューは開かない
    send(press, x, y)
    send(move, x+40, y+10)
    assert graph.origin == before+QPointF(40, 10) and graph.cursor().shape() == Qt.CursorShape.ClosedHandCursor
    send(move, x, y)
    send(release, x, y)
    assert len(menus) == 1 and graph.origin == before and graph.mode is None
    assert graph.cursor().shape() != Qt.CursorShape.ClosedHandCursor
    # 途中でやめると、元の位置に戻る
    send(press, x, y)
    send(move, x+40, y+10)
    graph.cancel()
    send(release, x+40, y+10)
    assert graph.origin == before and len(menus) == 1
    # 空いた場所の左ドラッグでは動かさない
    left = Qt.MouseButton.LeftButton
    send(press, 2, 2, left)
    send(move, 60, 60, left)
    send(release, 60, 60, left)
    assert graph.origin == before and page.view["choice"] is None


def test_view_is_kept(page, win):
    build(page)
    page.select(("state", "Walk"))
    page.graph.scale, page.graph.origin = .8, QPointF(12, 34)
    page.edit_animation()
    assert win.layout_id == 3 and win.session.animation == "Walk" and win.timeline.isVisible()
    win.layout_mode(4)
    assert page.view["choice"] == ("state", "Walk") and page.graph.choice == ("state", "Walk")
    # ほかのタブを開いて戻っても、同じ場所を示す
    win.load("Other/Pair")
    assert win.layout_id == 4 and page.group is None
    win.tabs.setCurrentIndex(0)
    assert (page.graph.scale, page.graph.origin, page.graph.fitting) == (.8, QPointF(12, 34), False)
    assert page.view["choice"] == ("state", "Walk")
    win.close_tab(1)


def test_build_graph_with_mouse(page, win, qtbot):
    count = len(win.session.undo_stack)
    drop(page, "Idle", 300, 200)
    drop(page, "Jump", 700, 200)
    assert [s["id"] for s in row(page)["states"]] == ["Idle", "Jump"] and row(page)["initial"] == "Idle"
    assert page.view["choice"] == ("state", "Jump") and len(win.session.undo_stack) == count+2
    # 縁からのドラッグで遷移、中のドラッグで移動。1 回のドラッグを 1 回の操作とする
    drag(qtbot, page, at(page, "Idle", 3), at(page, "Jump"))
    item = row(page)["transitions"][0]
    assert (item["from"], item["to"], item["when"], item["blend"]) == ("Idle", "Jump", "End", 10)
    assert page.view["choice"] == ("edge", ("Idle", "Jump"), 0) and page.transition() == item
    old = page.states()["Jump"]
    drag(qtbot, page, at(page, "Jump"), at(page, "Jump")+QPointF(0, 90*page.graph.scale))
    new = page.states()["Jump"]
    assert new["x"] == old["x"] and abs(new["y"]-old["y"]-90) <= 10 and new["y"] % 10 == 0
    assert len(win.session.undo_stack) == count+4
    # 途中でやめると、元の位置に戻る
    graph = page.graph
    qtbot.mousePress(graph, Qt.MouseButton.LeftButton, pos=at(page, "Jump").toPoint())
    graph.carried = (0, 0)
    win.cancel()
    assert graph.mode is None and page.states()["Jump"] == new
    # Del は、付いた遷移も消す。元に戻すと両方戻る
    win.activateWindow()
    graph.setFocus()
    qtbot.waitUntil(graph.hasFocus)
    qtbot.keyClick(graph, Qt.Key.Key_Delete)
    assert list(page.states()) == ["Idle"] and not row(page)["transitions"]
    win.undo()
    assert list(page.states()) == ["Idle", "Jump"] and len(row(page)["transitions"]) == 1
    assert win.save()
    data = json.loads((win.store.root/"Mini/Animation.json").read_text("utf-8"))
    assert data["type"] == "AnimationStates" and len(data["groups"][0]["layers"][0]["states"]) == 2


def test_menu(page, win):
    build(page)
    graph = page.graph
    menu = graph.menu(QPointF(-500, -500))
    assert [a.text() for a in menu.actions()] == ["ステートを追加", "貼り付け", "「どのステートからでも」を置く"]
    assert not menu.actions()[1].isEnabled()
    menu.actions()[0].menu().actions()[-1].trigger()
    assert page.state()["animation"] is None and page.state()["id"] == "Empty"
    menu = graph.menu(graph.nodes()["Walk"].center())
    entries = {a.text(): a for a in menu.actions()}
    assert list(entries) == ["最初のステートにする", "ここから再生", "コピー", "複製", "削除"]
    entries["最初のステートにする"].trigger()
    assert row(page)["initial"] == "Walk"
    entries["複製"].trigger()
    assert page.state()["id"] == "Walk_2" and page.state()["loop"]
    entries["コピー"].trigger()
    graph.menu(QPointF(-900, -900)).actions()[1].trigger()
    assert page.state()["id"] == "Walk_3"
    entries["削除"].trigger()
    assert "Walk" not in page.states() and all("Walk" not in (t["from"], t["to"]) for t in row(page)["transitions"])
    # 「どのステートからでも」は、置いて遷移を作ると残る
    graph.menu(QPointF(-1300, -1300)).actions()[2].trigger()
    assert "*" in graph.nodes()
    page.add_transition("*", "Jump")
    assert page.transition()["from"] == "*" and page.transition()["when"] == "Immediate"


def test_kinds(page, win):
    """ステートと遷移を種類で色分けする。条件のない遷移は、文字でも自動と分かる。"""
    build(page)
    graph = page.graph
    assert win.operate([
        dict(type="SetState", groupId="Game", layer=0, state=dict(id="Rest", animation=None, x=0, y=200)),
        *(dict(type="AddTransition", groupId="Game", transition=t) for t in (
            {"from": "Rest", "to": "Idle", "conditions": [dict(parameter="Walking", value=True)]},
            {"from": "*", "to": "Rest", "conditions": [dict(parameter="Jump")]},
            {"from": "Jump", "to": "Idle", "conditions": [dict(parameter="Jump")]}))])
    assert {s["id"]: graph.state_kind(s) for s in graph.row["states"]} == dict(Idle="loop", Walk="loop", Jump="once", Rest="still")
    rows = graph.row["transitions"]
    found = {key: [graph.edge_kind(rows[n]) for n in items] for key, items in graph.edges().items()}
    assert found == {("Idle", "Walk"): ["loop"], ("Walk", "Idle"): ["loop"], ("Idle", "Jump"): ["loop"],
                     ("Jump", "Idle"): ["once", "loop"], ("Rest", "Idle"): ["still"], ("*", "Rest"): ["loop"]}
    end = next(t for t in rows if t["from"] == "Jump" and not t.get("conditions"))
    assert graph.edge_text(end) == "自動: 終了時" and graph.edge_text(rows[0]) == "指示: Walking"
    assert not graph.grab().toImage().isNull()
    # ステートがオンにする変数だけの条件は、指示を待つものと分ける。ほかの条件もあれば、指示を待つ
    marker = page.markers("Jump")[0]
    assert win.operate([
        dict(type="SetState", groupId="Game", state=dict(id="Jump", signals=[dict(marker=marker, parameter="Jump")])),
        dict(type="AddTransition", groupId="Game", transition={
            "from": "Walk", "to": "Jump", "conditions": [dict(parameter="Jump"), dict(parameter="Walking", value=True)]})])
    rows = graph.row["transitions"]
    found = {key: [graph.edge_kind(rows[n]) for n in items] for key, items in graph.edges().items()}
    assert found[("Idle", "Jump")] == found[("*", "Rest")] == ["signal"] and found[("Jump", "Idle")] == ["once", "signal"]
    assert found[("Walk", "Jump")] == ["loop"] and found[("Rest", "Idle")] == ["still"]
    assert graph.edge_text(rows[graph.edges()[("Idle", "Jump")][0]]).startswith("アニメ: ")


@pytest.mark.parametrize("dx, dy", [(200, 0), (-200, 0), (0, 90), (0, -90), (180, 70), (500, 0)])
def test_label_place(dx, dy):
    """札はステートに重ねない。間が狭くて収まらなければ、矢印も隠さない。"""
    rects = [QRectF(0, 0, WIDTH, HEIGHT), QRectF(dx, dy, WIDTH, HEIGHT)]
    a, b = Graph.line(("A", "B"), dict(A=rects[0], B=rects[1]))
    spot = Graph.label_place(a, b, 170, rects)
    box = QRectF(spot.x()-85, spot.y()-10, 170, 20)
    assert not any(box.intersects(rect) for rect in rects)
    # 横の間が札より狭いときは、線から離す
    assert abs(dx) not in (180, 200) or not box.contains(a*.5+b*.5)


def test_trace_signal(page, win, monkeypatch):
    """矢印の文字のダブルクリックで、変数をオンにしているステートを、別のレイヤーでも開く。"""
    monkeypatch.setattr(tips_module, "active", lambda: True)
    monkeypatch.setattr(tips_module.Tips, "enabled", True)
    build(page)
    marker = page.markers("Jump")[0]
    assert win.operate([
        dict(type="SetStateLayer", groupId="Game", layer=1, name="腕"),
        dict(type="SetState", groupId="Game", layer=1, state=dict(id="Rest", animation=None, x=0, y=0)),
        dict(type="SetState", groupId="Game", layer=1, state=dict(id="Cue", animation=None, x=300, y=0)),
        dict(type="AddTransition", groupId="Game", layer=1, transition={
            "from": "Rest", "to": "Cue", "conditions": [dict(parameter="Jump")]}),
        dict(type="SetState", groupId="Game", state=dict(id="Jump", signals=[dict(marker=marker, parameter="Jump")]))])
    graph, tips = page.graph, tips_module.finder(page.graph)
    page.tabs.setCurrentIndex(1)
    graph.grab()
    assert page.view["layer"] == 1 and graph.label_font().pixelSize() == graph.font().pixelSize()-4

    def send(kind, point, button=Qt.MouseButton.LeftButton):
        graph.event(QMouseEvent(kind, point, graph.mapToGlobal(point), button, button, Qt.KeyboardModifier.NoModifier))

    def double(key):
        point = graph.labels[key].center()*graph.scale+graph.origin
        send(QEvent.Type.MouseButtonPress, point)
        send(QEvent.Type.MouseButtonRelease, point)
        assert page.view["choice"] == ("edge", key, 0)
        graph.origin += QPointF(0, -80)              # タイムラインが出て、図が動いたとき
        send(QEvent.Type.MouseButtonDblClick, point)
        send(QEvent.Type.MouseButtonRelease, point)

    key = "Rest", "Cue"
    send(QEvent.Type.MouseMove, graph.labels[key].center()*graph.scale+graph.origin, Qt.MouseButton.NoButton)
    assert tips.target is graph and "0: " in tips.label.text() and marker in tips.label.text() and "ダブルクリック" in tips.label.text()
    double(key)
    assert page.view["layer"] == 0 and page.view["choice"] == ("state", "Jump") and page.tabs.currentIndex() == 0
    assert page.form.widget().findChild(QWidget, "spot") and graph.mode is None
    # 選び直すと、目立たせるのをやめる
    page.select(("state", "Jump"))
    assert not page.form.widget().findChild(QWidget, "spot")
    # 変数をオンにするステートがなければ、そのことを知らせる
    messages = []
    monkeypatch.setattr(win.statusBar(), "showMessage", lambda text, *_: messages.append(text))
    page.stop()
    page.select(None)
    graph.grab()
    double(("Idle", "Walk"))
    assert "ゲームが値を変えます" in messages[-1] and page.view["choice"] == ("edge", ("Idle", "Walk"), 0)
    page.select(None)
    graph.fit_now()
    graph.grab()
    double(("Jump", "Idle"))
    assert "自動で移ります" in messages[-1]


def test_border_tip(page, win, monkeypatch):
    """縁に乗せている間だけ、矢印を引けることを示す。"""
    monkeypatch.setattr(tips_module, "active", lambda: True)
    monkeypatch.setattr(tips_module.Tips, "enabled", True)
    build(page)
    graph, tips = page.graph, tips_module.finder(page.graph)
    rect = graph.nodes()["Idle"]
    border, inside = (p*graph.scale+graph.origin for p in (rect.topLeft()+QPointF(4, 27), rect.center()))

    def send(kind, point, button=Qt.MouseButton.NoButton):
        graph.event(QMouseEvent(kind, point, graph.mapToGlobal(point), button, button, Qt.KeyboardModifier.NoModifier))

    def shown():
        return tips.target is graph and tips.label.text() == "ドラッグすると、遷移の矢印を引けます"

    move = QEvent.Type.MouseMove
    send(move, inside)
    assert not shown()
    send(move, border)
    assert shown() and graph.cursor().shape() == Qt.CursorShape.CrossCursor
    send(move, inside)
    assert not shown()
    send(move, border)
    send(QEvent.Type.MouseButtonPress, border, Qt.MouseButton.LeftButton)
    send(move, border+QPointF(2, 0), Qt.MouseButton.LeftButton)
    assert graph.mode == "connect" and not shown()
    graph.cancel()
    send(move, border)
    assert shown()
    graph.leaveEvent(QEvent(QEvent.Type.Leave))
    assert not shown()


def test_state_labels(page, win, monkeypatch):
    """項目名に乗せると、ステートとアニメーションの違いを示す。"""
    monkeypatch.setattr(tips_module, "active", lambda: True)
    monkeypatch.setattr(tips_module.Tips, "enabled", True)
    build(page)
    page.select(("state", "Idle"))
    body = page.form.widget()
    texts = {"名前": "任意のステート名です", "アニメ": "再生するアニメーションです", "時間": "アニメーションの再生時間です"}
    labels = {w.text(): w for w in body.findChildren(QLabel) if w.text() in texts}
    assert {name: w.toolTip() for name, w in labels.items()} == texts
    for name, label in labels.items():
        QApplication.sendEvent(label, QEvent(QEvent.Type.Enter))
        shown = next(t for t in win.findChildren(tips_module.Tips) if t.target is label)
        assert shown.label.text() == texts[name]


def test_state_form(page, win, monkeypatch):
    build(page)
    page.graph.choose(("state", "Jump"))
    press(page, "オンにする変数を追加")
    assert page.state()["signals"] == [dict(marker="Up", parameter="Jump")]
    pick(page, "Land", "Up")
    assert page.state()["signals"] == [dict(marker="Land", parameter="Jump")]
    press(page, "×")
    assert "signals" not in page.state()
    box = next(b for b in page.form.widget().findChildren(QCheckBox) if b.text() == "ループ")
    box.click()
    assert page.state()["loop"] and page.form.widget().isAncestorOf(box)        # 値だけの変更では作り直さない
    pick(page, "Attack", "Jump")
    assert page.state()["animation"] == "Attack"
    answer(monkeypatch, ("Leap", "跳ぶ", "説明"))
    press(page, "ID と説明…")
    assert page.state() == page.states()["Leap"] and page.state()["name"] == "跳ぶ"
    assert {t["to"] for t in row(page)["transitions"]} == {"Walk", "Idle", "Leap"}
    count = len(win.session.undo_stack)
    win.undo()
    assert "Jump" in page.states() and len(win.session.undo_stack) == count-1


def test_name_is_flushed(page, win, qtbot):
    build(page)
    page.graph.choose(("state", "Walk"))
    field = next(f for f in page.form.widget().findChildren(QLineEdit) if f.maxLength() == 100)
    win.activateWindow()
    field.setFocus()
    qtbot.waitUntil(field.hasFocus)
    qtbot.keyClicks(field, "Run")
    assert win.save() and page.states()["Walk"]["name"] == "Run"
    assert "Run" in (win.store.root/"Mini/Animation.json").read_text("utf-8")


def test_transition_form(page, win):
    build(page)
    page.graph.choose(("edge", ("Jump", "Idle"), 0))
    pick(page, "アニメーションイベント", "アニメーション終了時")
    assert page.transition() == {"from": "Jump", "to": "Idle", "when": "Marker", "marker": "Up", "blend": 0}
    pick(page, "Land", "Up")
    offset, blend = spin(page)
    offset.setValue(-5)
    blend.setValue(-12)
    assert spin(page) == [offset, blend]
    assert {"marker": "Land", "offset": -5, "blend": -12}.items() <= page.transition().items()
    press(page, "判定する変数を追加")
    pick(page, "Speed", "Walking")
    pick(page, "≧", "＞")
    spin(page)[0].setValue(1.5)
    assert page.transition()["conditions"] == [dict(parameter="Speed", compare="GreaterOrEqual", value=1.5)]
    assert page.describe(page.transition()) == "Speed ≧ 1.5、「Land」以降"
    press(page, "×")
    assert "conditions" not in page.transition()
    # イベントのないアニメーションでは「アニメーションイベント」にできず、欄は元の値に戻る
    page.graph.choose(("edge", ("Walk", "Idle"), 0))
    pick(page, "アニメーションイベント", "すぐ")
    assert page.transition()["when"] == "Immediate" and any(b.currentText() == "すぐ" for b in page.form.widget().findChildren(QComboBox))
    # 優先順と、同じ向きの複数の遷移
    page.add_transition("Idle", "Walk")
    assert page.view["choice"] == ("edge", ("Idle", "Walk"), 1)
    press(page, "▲")
    press(page, "▲")
    assert page.view["choice"] == ("edge", ("Idle", "Walk"), 0) and not page.transition().get("conditions")
    page.remove()
    assert page.transition()["conditions"] and len(page.graph.edges()["Idle", "Walk"]) == 1
    # 「なし」へ移る遷移では、始まりを遅らせられない
    assert win.operate(dict(type="SetState", groupId="Game", state=dict(id="Walk", animation=None)))
    assert spin(page)[-1].minimum() == 0


def test_groups_and_layers(page, win, monkeypatch):
    build(page)
    answer(monkeypatch, ("Event", "イベント用", ""), ("Play", "ゲーム用", "説明"), ("Copy", "", ""))
    page.create_group()
    assert page.group["id"] == "Event" and page.groups.count() == 2 and page.groups.currentItem().text() == "イベント用"
    page.open("Game")
    page.graph.scale, page.graph.origin, page.graph.fitting = .7, QPointF(1, 2), False
    page.rename_group()
    assert page.group["id"] == "Play" and page.group["memo"] == "説明" and page.graph.scale == .7
    page.copy_group()
    assert page.group["id"] == "Copy" and len(page.group["layers"][0]["states"]) == 3
    page.add_layer()
    assert page.row["layer"] == 1 and page.tabs.count() == 2 and page.tabs.currentIndex() == 1
    page.move_layer(5)
    assert page.row["layer"] == 5 and [r["layer"] for r in page.group["layers"]] == [0, 5]
    # 同じアニメーションは、違うレイヤーで使えない
    page.add_state("Idle", 0, 0)
    assert not page.row["states"] and "違うレイヤー" in win.statusBar().errors[-1][1]
    page.delete_layer()
    assert page.row["layer"] == 0
    asked = []
    monkeypatch.setattr(states_module, "choose", lambda *a, **_: asked.append(a) or None)
    page.delete_group()
    assert len(page.doc.groups) == 3 and "Copy" in asked[0][2]
    monkeypatch.setattr(states_module, "choose", lambda *a, **_: 0)
    page.delete_group()
    assert [g["id"] for g in page.doc.groups] == ["Play", "Event"]


def test_play_with_parameters(page, win, qtbot):
    build(page)
    revision = win.session.doc
    page.controls["Walking"].click()                    # 止まっていれば、再生を始める
    page.timer.stop()
    assert page.running and page.play_button.text() == "Ⅱ 一時停止"
    page.advance(20)
    assert page.machine.layers[0].state["id"] == "Walk" and page.graph.used == (0, 0)
    assert page.log.item(0).text().endswith("Idle → Walk")
    page.controls["Walking"].click()
    page.advance(1)
    page.controls["Jump"].click()
    page.advance(1)
    assert page.machine.layers[0].state["id"] == "Jump"
    page.advance(30)
    assert "イベント「Up」" in page.log.item(0).text()
    assert page.stage.doc.nodes["Dot"]["position"]["x"] == pytest.approx(30, abs=1)
    page.advance(30)
    assert page.machine.layers[0].state["id"] == "Idle"
    # 試しても、制作データは変わらない
    assert win.session.doc is revision
    page.toggle()
    assert not page.running and page.play_button.text() == "▶ 続ける"
    # 図の位置と名前の変更では止めず、動きが変わる編集では止める
    page.move_state("Idle", 50, 50)
    assert page.machine is not None
    assert win.operate(dict(type="SetState", groupId="Game", state=dict(id="Idle", loop=False)))
    assert page.machine is None and not page.stop_button.isEnabled()
    page.run("play", "Jump")
    page.timer.stop()
    assert page.machine.layers[0].state["id"] == "Jump"
    hold = next(b for b in page.parameters.widget().findChildren(QPushButton) if b.text() == "押す間")
    hold.pressed.emit()
    assert page.machine.values["Walking"] is True and page.trial["Walking"]
    hold.released.emit()
    assert page.machine.values["Walking"] is False
    page.controls["Speed"].setValue(2.5)
    assert page.machine.values["Speed"] == 2.5
    # ほかのレイアウトに移ると止め、試した値は残す
    win.layout_mode(2)
    assert page.machine is None and not page.timer.isActive()
    win.layout_mode(4)
    assert page.controls["Speed"].value() == 2.5


def test_playback_runs_in_real_time(page, qtbot):
    build(page)
    page.run("play", "Jump")
    qtbot.waitUntil(lambda: page.machine.now > 5, timeout=5000)
    page.stop()
    assert page.machine is None and page.stage.doc.nodes["Dot"]["position"]["x"] == 0


def test_parameter_dialog(page, win, monkeypatch):
    build(page)
    shown = []

    class Dialog:
        def __init__(self, parent, what, refusal, key, name, memo, original, extra):
            self.extra = dict(extra)
            shown.append(self)

        def exec(self):
            return Dialog.reply(self)

        def done(self, code):
            pass

        def values(self):
            return Dialog.answer

    monkeypatch.setattr(states_module, "NameDialog", Dialog)
    Dialog.reply = lambda self: self.extra["残す長さ"].setValue(12) or 1
    Dialog.answer = "Fire", "撃つ", ""
    page.ask_parameter("Trigger")
    assert group(page)["parameters"][-1] == dict(id="Fire", name="撃つ", type="Trigger", holdFrames=12)
    Dialog.reply = lambda self: self.extra["既定値"].setChecked(True) or 1
    Dialog.answer = "Moving", "", ""
    page.ask_parameter("Bool", "Walking")
    assert group(page)["parameters"][0] == dict(id="Moving", type="Bool", default=True)
    assert row(page)["transitions"][0]["conditions"][0]["parameter"] == "Moving" and page.controls["Moving"].isChecked()
    # 使っているものは削除できない
    Dialog.reply = lambda self: 2
    page.ask_parameter("Bool", "Moving")
    assert len(group(page)["parameters"]) == 4
    page.ask_parameter("Trigger", "Fire")
    assert len(group(page)["parameters"]) == 3


def test_delete_animation_shows_users(page, win, monkeypatch):
    build(page)
    texts, buttons = [], timeline_module.QMessageBox.StandardButton
    replies = iter((buttons.No, buttons.Yes))
    monkeypatch.setattr(timeline_module.QMessageBox, "question", lambda *a, **_: texts.append(a[2]) or next(replies))
    page.graph.choose(("state", "Walk"))
    page.edit_animation()
    win.timeline.run("delete")
    assert "Game/Walk" in texts[0] and "Walk" in win.session.doc.animations
    win.timeline.run("delete")
    assert "Walk" not in win.session.doc.animations and len(texts) == 2
    win.layout_mode(4)
    assert "ありません" in page.graph.notes["Walk"]
    page.play("Walk")
    page.stop()


@pytest.mark.parametrize("reply,signal,marker", [(0, "Hand", "Hand"), (1, "Up", "Up"), (None, "Up", "Up")])
def test_rename_event_asks(page, win, monkeypatch, reply, signal, marker):
    build(page)
    assert win.operate([dict(type="SetState", groupId="Game", state=dict(id="Jump", signals=[dict(marker="Up", parameter="Jump")])),
                        dict(type="UpdateTransition", groupId="Game", layer=0, index=3, values=dict(when="Marker", marker="Up"))])
    page.graph.choose(("state", "Jump"))
    page.edit_animation()
    win.timeline.seek(12)
    texts, inputs = [], iter(("Hand", "", "12"))
    monkeypatch.setattr(timeline_module, "ask", lambda *_: "0  Up")
    monkeypatch.setattr(timeline_module, "input_text", lambda *_: next(inputs))
    monkeypatch.setattr(timeline_module, "choose", lambda *a: texts.append(a) or reply)
    count = len(win.session.undo_stack)
    win.timeline.run("event_edit")
    assert "Game/Jump の変数をオンにする操作、Game の Jump から Idle への遷移" in texts[0][3]
    names = [e["name"] for e in win.session.doc.animations["Jump"]["events"]]
    assert names == (["Up", "Land"] if reply is None else ["Hand", "Land"])
    layer = win.session.doc.groups[0]["layers"][0]
    assert layer["states"][2]["signals"][0]["marker"] == signal and layer["transitions"][3]["marker"] == marker
    assert len(win.session.undo_stack) == count+(reply is not None)


def test_readonly(page, win):
    build(page)
    page.play()
    win.session.doc = replace(win.session.doc, readonly="UNSUPPORTED_VERSION")
    win.refresh()
    assert not page.form.widget().isEnabled() and not page.arrange_button.isEnabled() and page.play_button.isEnabled()
    assert not page.edit(dict(type="ArrangeStates", groupId="Game"))
    win.layout_mode(2)
    assert win.layout_buttons[4].isEnabled()


def test_needs_composite(page, win):
    """複合スプライトを開いていなければ、図の編集を使えない。"""
    build(page)
    page.play()
    win.close_tab(0) if not win.session.dirty else win.save() and win.close_tab(0)
    assert win.session is None and win.layout_id == 2 and page.machine is None
    assert not win.layout_buttons[4].isEnabled() and not page.box.isVisible()
    win.layout_mode(4)
    assert win.layout_id == 2 and not win.layout_buttons[4].isChecked()


def test_everything_has_tips(page, win):
    build(page)
    for choice in (None, ("state", "Jump"), ("edge", ("Idle", "Walk"), 0)):
        page.graph.choose(choice)
        assert missing(win) == []
    page.graph.grab()
    page.stage.grab()


# --- 遷移のタイムライン

def edge(page, source, target, order=0):
    page.graph.choose(("edge", (source, target), order))
    return page.time


def slide(qtbot, page, x, y, frames, release=True):
    """タイムラインの (x, y) から、frames フレーム分だけドラッグする。"""
    time = page.time
    start, step = QPointF(x, y), time.x(1)-time.x(0)
    qtbot.mousePress(time, Qt.MouseButton.LeftButton, pos=start.toPoint())
    begin = QPointF(start.toPoint())
    for n in (1, 2, 3):
        point = begin+QPointF(step*frames*n/3, 0)
        time.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, point, time.mapToGlobal(point), Qt.MouseButton.NoButton,
                                        Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    if release:
        qtbot.mouseRelease(time, Qt.MouseButton.LeftButton, pos=point.toPoint())


def grip(time):
    return time.x(time.trial.at+abs(time.trial.blend)), HANDLE


def bar(time):
    """先の帯の中で、つまみと線から離れた位置。"""
    return time.x(time.trial.start)+14, LOW+BAND/2


def test_time_shows_only_for_transition(page, win):
    build(page)
    assert page.time_box.isHidden()
    time = edge(page, "Idle", "Walk")
    assert not page.time_box.isHidden() and (time.trial.at, time.trial.blend) == (30, 8)
    # 位置を決めていなければ、つなぐ途中の姿を示す
    assert time.head == 34 and page.stage.scene is not None
    page.graph.choose(("state", "Idle"))
    assert page.time_box.isHidden() and page.check is None


def test_time_blend(page, win, qtbot):
    build(page)
    time, before = edge(page, "Idle", "Walk"), page.doc
    slide(qtbot, page, *grip(time), 12, release=False)
    # 動かしている間は、データを変えない
    assert time.trial.blend == 20 and page.doc is before
    qtbot.mouseRelease(time, Qt.MouseButton.LeftButton)
    assert page.transition()["blend"] == 20 and spin(page)[-1].value() == 20
    win.undo()
    assert page.transition()["blend"] == 8 and page.time.trial.blend == 8
    # 遅らせてつなぐ
    page.late.click()
    assert page.transition()["blend"] == -8 and page.time.trial.start == page.time.trial.at+8
    slide(qtbot, page, *grip(time), -30)
    assert page.transition()["blend"] == -1
    page.late.click()
    assert page.transition()["blend"] == 1
    slide(qtbot, page, *grip(time), -30)
    assert page.transition()["blend"] == 0 and not page.late.isEnabled()


def test_time_moment(page, win, qtbot):
    build(page)
    # 「すぐ」は、試す時刻だけが変わる
    time, before = edge(page, "Idle", "Walk"), page.doc
    slide(qtbot, page, *bar(time), 10)
    assert time.trial.at == 40 and page.doc is before
    edge(page, "Walk", "Idle")
    assert time.trial.at == 20
    edge(page, "Idle", "Walk")
    assert time.trial.at == 40
    # 「アニメーション終了時」は動かせない
    edge(page, "Jump", "Idle")
    assert time.trial.at == 48 and not time.movable
    slide(qtbot, page, *bar(time), 10)
    assert time.trial.at == 48 and page.doc is before
    # 「アニメーションイベント」は、ずらしが変わる
    pick(page, "アニメーションイベント", "アニメーション終了時")
    assert page.transition()["when"] == "Marker" and time.trial.marker == 12
    slide(qtbot, page, *bar(time), 5)
    assert page.transition()["offset"] == 5 and time.trial.at == 17
    slide(qtbot, page, *bar(time), -100)
    assert page.transition()["offset"] == -12 and time.trial.at == 0


def test_time_trial_loops(page, win):
    build(page)
    edge(page, "Idle", "Jump")
    page.toggle_trial()
    page.timer.stop()
    check, before = page.check, page.doc
    assert page.trying and page.time.head == check.begin == 0 and check.end == 30+4+30
    page.advance(63)
    assert page.time.head == 63
    page.advance(2)
    assert page.time.head == 1 and page.doc is before and not page.trial
    # 途中で値を変えても続ける
    page.put_transition(blend=20)
    assert page.trying and page.check.end == 80
    # 図の再生とは同時に動かさない
    page.play()
    assert not page.trying and page.machine is not None
    page.toggle_trial()
    assert page.trying and page.machine is None
    page.graph.choose(("state", "Idle"))
    assert not page.trying and not page.timer.isActive()


def test_time_seek_and_cancel(page, win, qtbot):
    build(page)
    time, before = edge(page, "Idle", "Walk"), page.doc
    qtbot.mouseClick(time, Qt.MouseButton.LeftButton, pos=QPointF(time.x(10), 8).toPoint())
    assert time.head == pytest.approx(10, abs=1)
    slide(qtbot, page, *grip(time), 12, release=False)
    assert time.trial.blend == 20
    qtbot.keyClick(win, Qt.Key.Key_Escape)
    assert time.trial.blend == 8 and time.held is None
    qtbot.mouseRelease(time, Qt.MouseButton.LeftButton)
    assert page.doc is before and not page.draft
    # 試す時刻も戻す
    slide(qtbot, page, *bar(time), 10, release=False)
    assert time.trial.at == 40
    qtbot.keyClick(win, Qt.Key.Key_Escape)
    assert time.trial.at == 30


def test_time_any_source(page, win):
    build(page)
    assert win.operate(dict(type="AddTransition", groupId="Game", transition={
        "from": "*", "to": "Walk", "when": "Marker", "marker": "Up", "blend": 4, "conditions": [dict(parameter="Jump")]}))
    time = edge(page, "*", "Walk")
    # イベントのあるステートを先に選ぶ
    assert not page.source.isHidden() and page.source.currentData() == "Jump" and time.trial.at == 12
    page.choose_source("Idle")
    assert time.trial.at is None and not page.try_button.isEnabled() and "アニメーションイベント" in time.message
    time.repaint()
    page.choose_source("Jump")
    assert page.try_button.isEnabled()
    edge(page, "Idle", "Walk")
    assert page.source.isHidden()


def test_time_empty_state(page, win, qtbot):
    """「なし」へ移るときは、遅らせられない。"""
    build(page)
    assert win.operate([dict(type="SetState", groupId="Game", layer=0, state=dict(id="Empty", animation=None, x=0, y=200)),
                        *(dict(type="AddTransition", groupId="Game", transition=t | dict(blend=6)) for t in (
                            {"from": "Idle", "to": "Empty"}, {"from": "Empty", "to": "Idle"}))])
    time = edge(page, "Idle", "Empty")
    assert not page.late.isEnabled()
    time.repaint()
    edge(page, "Empty", "Idle")
    assert page.late.isEnabled() and time.trial.at == 0 and time.trial.begin == -30
    time.repaint()
    page.toggle_trial()
    page.advance(20)
    assert page.trying


def test_time_readonly_and_tips(page, win):
    build(page)
    edge(page, "Idle", "Walk")
    assert not missing(page.graph_pane)
    doc = win.session.doc
    win.session.doc = replace(doc, readonly="UNSUPPORTED_VERSION")
    win.refresh()
    assert not page.time.editable and page.time.movable and not page.late.isEnabled()
    assert page.time.part(QPointF(*grip(page.time))) != "blend"
