"""パーティクルの画面編集。CLI と同じ規則で編集し、表示・選択・履歴を他のタブと混ぜない。"""

import json

import numpy as np
from PIL import Image
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtWidgets import QComboBox, QDialog, QLineEdit, QMessageBox, QTreeWidget, QWidget
import pytest

from sprite_master.application.editing import apply
from sprite_master.application.exporting import export
from sprite_master.core.particle_scene import ParticleScene
from sprite_master.gui import behaviors, catalog
from sprite_master.gui.output import Options
from sprite_master.gui.window import Window
from test_p1 import cli
from test_p2 import ops
from test_p8_files import PARTS, contents, fire

LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def win(fire, qtbot):
    with fire.editor() as storage:
        result = Window(storage)
        qtbot.addWidget(result, before_close_func=lambda w: setattr(w, "session", None))
        assert result.load("Fire")
        result.show()
        qtbot.waitUntil(result.isVisible)
        result.playback.seek(.5)
        yield result
        result.playback.timer.stop()


def idle(win, qtbot):
    qtbot.waitUntil(lambda: win.preview.job is None and win.preview.cache is not None
                    and win.preview.cache[0] == win.preview.serial)


def field(win, path):
    return win.behavior_settings.findChild(QWidget, path)


def enter(win, path, value):
    """欄へ入力し、確定させる。"""
    widget = field(win, path)
    if hasattr(widget, "setValue"):
        widget.setValue(value)
        widget.editingFinished.emit()
    else:
        widget.setCurrentIndex(widget.findData(value))
        widget.activated.emit(widget.currentIndex())


def node(win, behavior, emitter=None):
    top = win.behaviors.topLevelItem(behavior)
    return top if emitter is None else top.child(emitter)


def emitter(win, index=0, behavior=0):
    return win.session.doc.definition["behaviors"][behavior]["emitters"][index]


def test_modes(win, qtbot):
    s = win.session
    assert s.mode == "Behavior" and s.play.behavior == "Burn"
    assert win.playback.isVisible() and not win.timeline.isVisible()
    assert win.behavior_box.isVisible() and not win.pose_box.isVisible() and not win.composite_box.isVisible()
    win.tree.setCurrentItem(win.tree.topLevelItem(0))
    assert s.mode == "Part" and not win.playback.isVisible() and win.pose_box.isVisible()
    hidden = {(n, a) for (n, a), f in win.inspector.fields.items() if not f.isVisible()}
    assert hidden == {("position", "x"), ("position", "y"), ("anchor", "x"), ("anchor", "y"), ("priority", None)}
    assert win.inspector.image.findText("画像なし") < 0
    idle(win, qtbot)
    assert win.preview.cache[1].items[0].box == (956, 536, 964, 544)
    win.animations.itemClicked.emit(win.animations.item(0))
    assert s.mode == "Animation" and s.animation == "Fade" and win.timeline.isVisible()
    assert win.timeline.grid.isRowHidden(0) and "priority" not in {p for _, p in win.timeline.model.rows}
    win.timeline.seek(5)
    idle(win, qtbot)
    assert win.preview.cache[1].items[0].box == (958, 538, 962, 542)
    win.behaviors.pick(node(win, 1, 0))
    assert s.mode == "Behavior" and (s.play.behavior, s.play.emitter) == ("Pop", "Spark")
    assert not s.dirty and not s.undo_stack


def test_menu_reasons(win):
    def state():
        return {a.text(): (a.isEnabled(), a.toolTip()) for m in win.menuBar().actions() for a in m.menu().actions()}
    rows = state()
    for name in ("イベント追加", "イベント編集", "イベントログ", "欠落参照修復", "孤立トラック整理"):
        assert not rows[name][0] and "パーティクル" in rows[name][1]
    win.load("Mini")
    assert state()["イベント追加"][0]


def test_tabs_do_not_mix(win, qtbot):
    fire_tab = win.session
    win.behaviors.pick(node(win, 0, 0))
    enter(win, "emission.rate", 20)
    win.playback.toggle()
    assert fire_tab.play.running
    assert win.load("Mini")
    mini = win.session
    assert not fire_tab.play.running and not win.playback.timer.isActive()
    assert not win.behaviors_box.isVisible() and not win.playback.isVisible() and win.timeline.isVisible()
    assert win.composite_box.isVisible() and win.pose_box.isVisible()
    assert win.inspector.fields["position", "x"].isVisible() and win.inspector.image.itemText(0) == "画像なし"
    idle(win, qtbot)
    assert not isinstance(win.preview.cache[1], ParticleScene)
    win.canvas.command("All")
    win.canvas.command("Copy")
    copied = mini.pixels
    win.tabs.setCurrentIndex(0)
    assert win.session is fire_tab and fire_tab.play.emitter == "Core"
    assert len(fire_tab.undo_stack) == 1 and not mini.undo_stack
    win.canvas.command("Paste")
    assert win.ready() and len(fire_tab.undo_stack) == 2
    h, w = min(copied.shape[0], 8), min(copied.shape[1], 8)
    np.testing.assert_array_equal(fire_tab.pixels[:h, :w], copied[:h, :w])
    win.undo()
    win.undo()
    assert not fire_tab.dirty
    win.redo()
    assert emitter(win)["emission"]["rate"] == 20


def test_every_field_is_one_step(win):
    """すべての入力欄が、それぞれ 1 回の取り消し単位で保存値へ届く。"""
    win.behaviors.pick(node(win, 0))
    s = win.session
    count = 0

    def check(path, value, read, expected=None):
        nonlocal count
        enter(win, path, value)
        count += 1
        assert len(s.undo_stack) == count, path
        data = read()
        for key in path.split("."):
            data = data[key]
        assert data == (value if expected is None else expected), path

    def behavior():
        return s.doc.definition["behaviors"][0]

    for path, value in (("duration", 2.5), ("warmupTime", .5), ("simulationSpace", "World"),
                        ("random.mode", "Fixed"), ("random.seed", 12)):
        check(path, value, behavior)
    field(win, "loop").click()
    count += 1
    assert behavior()["loop"] is False
    win.behaviors.pick(node(win, 0, 0))
    for path, value in (
            ("blendMode", "Additive"), ("orientation", "Velocity"), ("emission.rate", 12.5), ("emission.startTime", .25),
            ("offset.x", 3), ("offset.y", -4), ("shape.type", "Circle"), ("shape.radius", 9), ("shape.innerRadius", 4),
            ("initial.directionMode", "Outward"), ("initial.direction", 30), ("initial.spread", 45),
            ("forces.gravity.x", 5), ("forces.gravity.y", -90), ("animation.mode", "Loop"), ("animation.speed", 2)):
        check(path, value, lambda: emitter(win))
    for name in ("initial.lifetime", "initial.speed", "forces.drag", "forces.radialAcceleration",
                 "forces.tangentialAcceleration", "initial.rotation", "initial.angularVelocity", "initial.scale"):
        assert field(win, name+".same").isChecked() and not field(win, name+".max").isEnabled()
        check(name+".min", 2, lambda: emitter(win))
        field(win, name+".same").click()
        check(name+".max", 3, lambda: emitter(win))
        # 逆転した入力は、変更した側に揃える。
        check(name+".min", 4, lambda: emitter(win))
        field(win, name+".max").setValue(3)
        field(win, name+".max").editingFinished.emit()
        count += 1
        data = emitter(win)
        for key in name.split("."):
            data = data[key]
        assert data == dict(min=3, max=3)
    color = field(win, "initial.color.max")
    color.setText("#ff8000")
    color.editingFinished.emit()
    count += 1
    assert emitter(win)["initial"]["color"] == dict(min="#FFFFFFFF", max="#FFFF8000")
    while s.undo_stack:
        win.undo()
    assert not s.dirty
    assert field(win, "initial.scale.same").isChecked()


def test_rejected_value(win):
    win.behaviors.pick(node(win, 0, 0))
    before = win.session.doc
    enter(win, "emission.startTime", 5)
    assert win.session.doc is before and field(win, "emission.startTime").value() == 0
    assert not win.session.undo_stack and win.statusBar().currentMessage()
    enter(win, "emission.rate", 100000)
    assert win.session.doc is before and field(win, "emission.rate").value() == 10


def test_bursts_and_curves(win, qtbot):
    win.behaviors.pick(node(win, 0, 0))
    bursts = field(win, "emission.bursts")
    bursts.add()
    bursts.add()
    bursts.table.item(0, 0).setText("0.5")
    assert emitter(win)["emission"]["bursts"] == [dict(time=0, count=10), dict(time=.5, count=10)]
    bursts.table.item(1, 1).setText("なし")
    assert emitter(win)["emission"]["bursts"][1]["count"] == 10
    bursts.table.selectRow(0)
    bursts.remove()
    assert emitter(win)["emission"]["bursts"] == [dict(time=.5, count=10)]

    keys = field(win, "scaleOverLife")
    for _ in range(3):
        keys.add()
    assert [k["time"] for k in emitter(win)["scaleOverLife"]] == [0, .5, 1]
    graph = field(win, "scaleOverLife.graph")
    start = graph.point(graph.keys[2]).toPoint()
    count = len(win.session.undo_stack)
    qtbot.mousePress(graph, LEFT, pos=start)
    for y in (30, 50, graph.height()-4):
        qtbot.mouseMove(graph, QPoint(start.x(), y))
        assert win.session.pending is not None and len(win.session.undo_stack) == count
    qtbot.mouseRelease(graph, LEFT, pos=QPoint(start.x(), graph.height()-4))
    assert len(win.session.undo_stack) == count+1 and win.session.pending is None
    assert emitter(win)["scaleOverLife"][2] == dict(time=1, value=0)
    ease = keys.table.cellWidget(2, 2)
    ease.setCurrentText("OutQuad")
    ease.activated.emit(0)
    assert emitter(win)["scaleOverLife"][2]["ease"] == "OutQuad"

    color = field(win, "colorOverLife")
    color.add()
    color.add()
    color.table.item(1, 1).setText("#00ff0000")
    assert emitter(win)["colorOverLife"] == [dict(time=0, value="#FFFFFFFF"), dict(time=1, value="#00FF0000")]


def test_scrub(win, qtbot):
    win.behaviors.pick(node(win, 0, 0))
    label = next(w for w in win.behavior_settings.findChildren(behaviors.Scrub) if w.text() == "初速" and w.isVisible())
    qtbot.mousePress(label, LEFT, pos=QPoint(2, 5))
    for x in (22, 42):
        qtbot.mouseMove(label, QPoint(x, 5))
    assert not win.session.undo_stack
    assert win.session.play.emitter_of()["initial"]["speed"] == dict(min=60, max=60)
    qtbot.mouseRelease(label, LEFT, pos=QPoint(42, 5))
    assert len(win.session.undo_stack) == 1 and emitter(win)["initial"]["speed"] == dict(min=60, max=60)


def test_gui_matches_cli(win, fire, qtbot):
    """同じ変更を GUI と CLI で行い、保存内容と描画結果を比べる。"""
    apply(win.storage, "Twin", ops(dict(type="CreateSprite", kind="Particle", name="Fire")), {}, create=True, owned=True)
    apply(win.storage, "Twin", ops(*PARTS), {}, owned=True)
    win.behaviors.pick(node(win, 0, 0))
    enter(win, "emission.rate", 24)
    enter(win, "shape.type", "Rectangle")
    enter(win, "shape.width", 40)
    enter(win, "initial.lifetime.min", .8)
    enter(win, "blendMode", "Additive")
    field(win, "scaleOverLife").add()
    win.behaviors.pick(node(win, 0))
    enter(win, "random.seed", 99)
    enter(win, "random.mode", "Fixed")
    ref = dict(type="SetEmitter", behaviorId="Burn", emitterId="Core")
    apply(win.storage, "Twin", ops(
        dict(ref, values=dict(emission=dict(rate=24), shape=dict(type="Rectangle", width=40, height=16), blendMode="Additive",
                              initial=dict(lifetime=dict(min=.8, max=.8)),
                              scaleOverLife=[dict(time=0, value=1)])),
        dict(type="SetBehavior", behaviorId="Burn", values=dict(random=dict(mode="Fixed", seed=99)))), {}, owned=True)
    assert win.save()
    left, right = contents(fire.root, "Fire"), contents(fire.root, "Twin")
    assert left.pop("Fire.json") == right.pop("Twin.json") and left == right
    win.snap.setChecked(False)
    win.settings()
    win.playback.seek(.7)
    shown = win.preview.frame()
    win.close()
    path = fire.root/"out.png"
    cli(fire.root, "render", "Fire", "--behavior", "Burn", "--time", ".7", "--screen", "1920x1080",
        "--pixel-snap", "off", "--output", str(path))
    with Image.open(path) as image:
        np.testing.assert_array_equal(np.asarray(image.convert("RGBA")), shown)


def test_playback(win, qtbot, monkeypatch):
    def tick():
        # 計算中は次のコマを要求しないため、表示済みになってから進める。
        qtbot.waitUntil(lambda: win.preview.job is None)
        panel.tick()

    win.behaviors.pick(node(win, 1, 0))
    play, panel = win.session.play, win.playback
    assert play.running and play.seed == 7
    now = [100.]
    monkeypatch.setattr("sprite_master.gui.playback.time.monotonic", lambda: now[0])
    panel.timer.stop()
    panel.last = now[0]
    play.time = 0
    now[0] += .4
    # 1 回の更新が遅れても、再生時刻は実時間に合わせる。
    tick()
    assert play.time == pytest.approx(.4)
    play.speed = 2
    now[0] += .1
    tick()
    assert play.time == pytest.approx(.6)
    play.speed = 1
    now[0] += 9
    tick()
    assert play.time == play.span == 1 and not play.running
    tick()
    assert not panel.timer.isActive()
    panel.toggle()
    assert play.running and play.time == 0
    panel.change_loop(True)
    assert play.player().loop and not win.session.doc.definition["behaviors"][1]["loop"]
    panel.seek(.25)
    panel.step(1)
    assert play.time == pytest.approx(.25+1/60) and not play.running
    panel.bars.seek.emit(.5)
    assert play.time == .5 and not win.session.dirty


def test_seed(win, monkeypatch):
    values = iter((11, 22, 33, 44))
    monkeypatch.setattr("sprite_master.application.playback.choose_seed", lambda behavior: next(values))
    play, panel = win.session.play, win.playback
    play.restart()
    assert play.seed == play.seed == 11
    panel.restart()
    assert play.seed == 22
    panel.another()
    assert play.seed == 33 and not win.session.dirty
    panel.fix_seed()
    assert win.session.doc.definition["behaviors"][0]["random"] == dict(mode="Fixed", seed=33)
    panel.restart()
    assert play.seed == 33
    panel.vary_seed()
    # 切り替えた直後は見た目を保ち、次の再生で変わる。
    assert play.definition()["random"]["mode"] == "Time" and play.seed == 33
    panel.restart()
    assert play.seed == 44 and len(win.session.undo_stack) == 2


def test_edit_while_playing(win, qtbot):
    win.behaviors.pick(node(win, 0, 0))
    play = win.session.play
    win.playback.toggle()
    seed, before = play.seed, play.time
    enter(win, "initial.speed.min", 200)
    assert play.running and play.seed == seed and play.time >= before
    win.playback.seek(.5)
    idle(win, qtbot)
    win.preview.repaint()
    scene = win.preview.cache[1]
    assert scene.clouds[0].emitter["initial"]["speed"]["min"] == 200
    # 計算中に変更した場合、古い結果は残さない。
    win.preview.request()
    win.playback.seek(.6)
    enter(win, "initial.speed.min", 10)
    idle(win, qtbot)
    np.testing.assert_array_equal(win.preview.cache[2], win.preview.frame())
    assert win.preview.cache[1].clouds[0].emitter["initial"]["speed"]["min"] == 10


def test_solo_and_hide(win, qtbot):
    win.operate(dict(type="DuplicateEmitter", behaviorId="Burn", emitterId="Core", newId="Back"))
    play = win.session.play
    node(win, 0, 1).setCheckState(0, Qt.CheckState.Unchecked)
    assert play.shown == {"Core"}
    idle(win, qtbot)
    assert [c.emitter["id"] for c in win.preview.cache[1].clouds] == ["Core"]
    win.behaviors.run("solo", "Burn", "Back")
    assert play.shown == {"Back"}
    win.undo()
    assert play.shown == {"Core"} and play.solo is None
    assert not win.session.dirty


def test_handles(win, qtbot):
    win.behaviors.pick(node(win, 0, 0))
    enter(win, "shape.type", "Circle")
    preview = win.preview
    preview.zoom_to("center")
    idle(win, qtbot)
    count = len(win.session.undo_stack)

    def drag(name, dx, dy):
        start = dict(preview.handles.points())[name]
        a, b = start.toPoint(), (start+QPointF(dx, -dy)).toPoint()
        qtbot.mousePress(preview, LEFT, pos=a)
        assert preview.handles.active == name
        qtbot.mouseMove(preview, (a+b)/2)
        qtbot.mouseMove(preview, b)
        qtbot.mouseRelease(preview, LEFT, pos=b)

    drag("radius", 14, 0)
    assert emitter(win)["shape"]["radius"] == 30 and len(win.session.undo_stack) == count+1
    assert field(win, "shape.radius").value() == 30
    drag("direction", 72, -72)
    assert emitter(win)["initial"]["direction"] == 0
    drag("spread", 0, 20)
    assert 60 < emitter(win)["initial"]["spread"] < 90
    drag("inner", -6, 0)
    assert emitter(win)["shape"]["innerRadius"] == 6
    drag("offset", 10, 20)
    assert emitter(win)["offset"] == dict(x=10, y=20)
    assert len(win.session.undo_stack) == count+5
    # 発生原点は制作データではなく、個人用設定に残す。
    drag("origin", -30, 12)
    assert win.session.play.origin == (930, 552) and len(win.session.undo_stack) == count+5
    assert win.management.preferences()["origins"] == {"Fire": [930, 552, 1920, 1080]}
    win.playback.center_origin()
    assert win.management.preferences()["origins"] == {}
    # 途中で取り消した操作は残さない。
    doc = win.session.doc
    qtbot.mousePress(preview, LEFT, pos=dict(preview.handles.points())["radius"].toPoint())
    qtbot.mouseMove(preview, QPoint(5, 5))
    assert win.session.pending is not None
    win.cancel()
    assert win.session.doc is doc and win.session.pending is None


def test_origin_is_restored(win, fire, qtbot):
    win.session.play.move_origin((100, 50), (1920, 1080))
    win.management.keep_origin(win.session)
    win.close_tab(0)
    assert win.load("Fire") and win.session.play.origin == (100, 50)


def test_world_trail(win):
    """World の粒子は、発生原点を動かしても発生した場所に残る。"""
    play = win.session.play
    win.operate(dict(type="SetBehavior", behaviorId="Burn", values=dict(simulationSpace="World")))
    win.operate(dict(type="SetEmitter", behaviorId="Burn", emitterId="Core",
                     values=dict(initial=dict(speed=dict(min=0, max=0)), animation=None, emission=dict(rate=2))))
    size = win.preview.canvas_size()
    play.seek(0)
    play.running = True
    play.advance(.25)
    play.move_origin((1160, 540), size)
    play.advance(.5)
    scene = play.shot().scene(*size, False)
    centers = scene.boxes[:, 0]+4
    assert centers.tolist() == [960, 1160]
    # Local と、停止して時刻を移した後は、すべて現在の原点に従う。
    play.seek(.75)
    assert (play.shot().scene(*size, False).boxes[:, 0]+4).tolist() == [1160, 1160]


def test_pick_particle(win, qtbot):
    win.behaviors.pick(node(win, 1))
    play = win.session.play
    win.playback.seek(.5)
    win.preview.zoom_to("center")
    idle(win, qtbot)
    box = win.preview.cache[1].boxes[0]
    point = win.preview.screen((box[:2]+box[2:])/2).toPoint()
    qtbot.mouseClick(win.preview, LEFT, pos=point)
    assert play.emitter == "Spark"
    qtbot.mouseClick(win.preview, LEFT, pos=QPoint(3, 3))
    assert play.emitter is None and play.behavior == "Pop"
    assert not win.session.dirty


def test_animation_editing(win, qtbot):
    s, panel = win.session, win.timeline
    win.timeline.select_animation(1)
    panel.seek(5)
    s.auto_key = True
    key, prop = panel.location()
    assert (key, prop) == ("Dot", "position")
    panel.editor.numbers["position", "x"].setValue(6)
    panel.editor.numbers["position", "y"].setValue(2)
    panel.run("write")
    row = s.doc.animations["Fade"]["tracks"][0]
    assert row["position"] == [dict(frame=5, value=dict(x=6, y=2), ease="Linear")] or row["position"][0]["x"] == 6
    panel.run("play")
    assert s.playing
    win.behaviors.pick(node(win, 0))
    assert not s.playing and s.mode == "Behavior"


def test_part_rules(win, monkeypatch):
    doc = win.session.doc
    assert not win.operate(dict(type="RemoveElement", elementId="Dot"))
    assert win.session.doc is doc and "使用中" in win.statusBar().currentMessage()
    win.operate(dict(type="RenameElement", elementId="Dot", newId="Ash"))
    assert win.session.selected == "Ash" and win.session.mode == "Part" and emitter(win)["elementId"] == "Ash"
    win.undo()
    assert win.session.selected == "Dot" and emitter(win)["elementId"] == "Dot"


def test_behavior_menu(win, monkeypatch):
    s, tree = win.session, win.behaviors
    names = iter(("Seed", "Next", "Copy", "Moved"))
    monkeypatch.setattr(behaviors.NameDialog, "exec", lambda dialog: dialog.key.setText("New") or 1)
    monkeypatch.setattr(behaviors, "input_text", lambda *_: next(names))
    monkeypatch.setattr(behaviors, "ask", lambda title, w, values: values[0])
    tree.run("add")
    assert (s.play.behavior, s.play.emitter) == ("New", None)
    tree.run("emit", "New")
    assert (s.play.behavior, s.play.emitter) == ("New", "Seed")
    tree.run("rename", "New", "Seed")
    assert s.play.emitter == "Next" and s.selected == "Dot"
    tree.run("copy", "New", "Next")
    assert s.play.emitter == "Copy"
    tree.run("up", "New", "Copy")
    assert [e["id"] for e in s.play.definition()["emitters"]] == ["Copy", "Next"] and s.play.emitter == "Copy"
    tree.run("send", "New", "Copy")
    assert (s.play.behavior, s.play.emitter) == ("Burn", "Moved")
    monkeypatch.setattr("sprite_master.gui.window.QMessageBox.question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    tree.run("remove", "Burn")
    assert s.play.behavior == "Pop" and len(s.undo_stack) == 7
    while s.undo_stack:
        win.undo()
    assert not s.dirty


def test_create_and_list(win, fire, monkeypatch):
    seen = {}

    def run(dialog):
        tree = dialog.findChild(QTreeWidget)
        if tree:
            box = dialog.findChild(QComboBox)
            for i in range(box.count()):
                box.setCurrentIndex(i)
                seen[box.itemText(i)] = [(tree.topLevelItem(r).text(0), tree.topLevelItem(r).text(1))
                                         for r in range(tree.topLevelItemCount()) if not tree.topLevelItem(r).isHidden()]
            return 0
        form = dialog.layout()
        boxes = dialog.findChildren(QComboBox)
        boxes[0].setCurrentIndex(boxes[0].findData("Particle"))
        assert not form.isRowVisible(boxes[1])
        dialog.name.setText("雨")
        dialog.parent_folder.setText("Effects")
        dialog.folder.setText("Rain")
        return 1

    monkeypatch.setattr(QDialog, "exec", run)
    catalog.create(win)
    assert win.session.doc.particle and win.session.base.target == "Effects/Rain" and win.session.mode == "Part"
    win.first_part("Drop")
    assert win.session.selected == "Drop" and win.session.doc.nodes["Drop"]["image"] == "Drop"
    assert win.save()
    data = json.loads((fire.root/"Effects/Rain/Rain.json").read_bytes())
    assert data["type"] == "Particle" and data["behaviors"] == [] and data["name"] == "雨" and "memo" not in data
    catalog.choose(win)
    kinds = dict(Mini="複合スプライト", Fire="パーティクル") | {"Effects/Rain": "パーティクル"}
    assert dict(seen["すべての種類"]) == kinds
    assert dict(seen["パーティクル"]) == {k: v for k, v in kinds.items() if v == "パーティクル"}
    shown = []
    monkeypatch.setattr("sprite_master.gui.management.ask", lambda title, w, rows: shown.extend(rows) or rows[-1])
    win.management.run("最近開いた項目")
    assert any(r.startswith("Fire") and "パーティクル" in r for r in shown) and win.session.base.target == "Fire"


def test_image_output(win, fire, tmp_path):
    win.behaviors.pick(node(win, 1))
    dialog = Options(win, win.session.doc, image=True)
    assert [dialog.anim.itemData(i) for i in range(dialog.anim.count())] == [
        ("behavior", "Burn"), ("behavior", "Pop"), ("animation", "Fade")]
    dialog.anim.setCurrentIndex(1)
    dialog.frame.setText("0.5")
    opt = dialog.options()
    assert (opt["behavior"], opt["time"], opt["seed"], opt["loop"]) == ("Pop", "0.5", 7, False)
    result = export(win.storage, "Fire", dict(opt, output=str(tmp_path/"pop.png"), **{"dry-run": True}), [], [], lambda *_: None, True)
    assert result["files"] if "files" in result else result


def test_close_stops(win, qtbot):
    win.playback.toggle()
    assert win.playback.timer.isActive()
    win.close()
    assert not win.playback.timer.isActive() and not win.preview.timer.isActive()


def test_empty_particle(win, qtbot):
    """パーツも挙動もない状態でも操作できる。"""
    with win.storage.access(write=True, owned=True):
        win.storage.create(win.storage.blank("Void", "Particle"))
    assert win.load("Void") and win.session.mode == "Part" and win.session.selected is None
    idle(win, qtbot)
    assert not win.preview.cache[2].any()
    win.timeline.run("create")
    assert "パーツ" in win.statusBar().currentMessage()
    for mode in (2, 3, 1):
        win.layout_mode(mode)
    win.behaviors.run("emit", "None")
    assert not win.session.dirty
