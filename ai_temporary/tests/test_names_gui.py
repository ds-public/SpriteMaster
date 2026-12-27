"""アニメーション、挙動、共通パレットの、名前と説明を確認する。"""

import json

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QLineEdit

from sprite_master.adapters.storage import Storage
from sprite_master.application.editing import apply
from sprite_master.core.model import Problem
from sprite_master.gui.naming import NameDialog, same_id
from sprite_master.gui.output import Options
from sprite_master.gui.tips import MEMO_LINES, MOTIONS, Tips, identity
from sprite_master.gui.window import Window
from test_p1 import cli
from test_p2 import ops

TIP = Qt.ItemDataRole.ToolTipRole
KEY = Qt.ItemDataRole.UserRole


@pytest.fixture
def root(tmp_path):
    store = Storage(tmp_path)
    for target, kind in (("Hero", "CompositeSprite"), ("Fire", "Particle")):
        apply(store, target, ops(dict(type="CreateSprite", kind=kind)), {}, create=True)
    apply(store, "Hero", ops(dict(type="CreateAnimation", animation="Walk", name="歩く", memo="右向き\n60 f"),
                             dict(type="CreateAnimation", animation="Idle")), {})
    apply(store, "Fire", ops(dict(type="CreateImage", image="Dot", width=8, height=8),
                             dict(type="AddElement", element=dict(id="Dot", image="Dot")),
                             dict(type="CreateAnimation", animation="Fade", name="消える", memo="だんだん薄く"),
                             dict(type="AddBehavior", behavior=dict(id="Burn", name="燃える", memo="ずっと続く",
                                                                    emitters=[dict(id="Main", elementId="Dot")])),
                             dict(type="AddBehavior", behavior=dict(id="Pop"))), {})
    apply(store, ".", ops(dict(type="CreatePalette", palette="BW", maxColors=4, name="白黒", memo="2 色だけ")), {})
    return tmp_path


@pytest.fixture
def win(root, qtbot, monkeypatch):
    with Storage(root).editor() as store:
        window = Window(store)
        qtbot.addWidget(window)
        monkeypatch.setattr(window, "may_close", lambda *a: True)       # 未保存のまま終えても、保存を尋ねない
        yield window


def data(root, path):
    return json.loads((root/path).read_text("utf8"))


def fill(monkeypatch, *values, seen=None, frames=None):
    def run(dialog):
        if seen is not None:
            seen.append(dialog.values())
        dialog.key.setText(values[0])
        dialog.name.setText(values[1])
        dialog.memo.setPlainText(values[2])
        if frames is not None:
            dialog.findChildren(QLineEdit)[-1].setText(frames)
        assert dialog.ok.isEnabled(), dialog.reason.text()+dialog.note.text()
        return 1
    monkeypatch.setattr(NameDialog, "exec", run)


def items(combo):
    return [(combo.itemText(i), combo.itemData(i), combo.itemData(i, TIP)) for i in range(combo.count())]


def test_dialog(qtbot):
    dialog = NameDialog(None, "挙動", same_id(["Burn"], "挙動"))
    qtbot.addWidget(dialog)
    for key, expected in (("", "入力して"), ("burn", "同じ ID"), ("あ", "使えない文字"), ("A-B_1", "")):
        dialog.key.setText(key)
        assert expected in dialog.reason.text() and dialog.ok.isEnabled() == (not expected)
    dialog.memo.setPlainText("あ"*1001)
    assert "1000 文字以内" in dialog.note.text() and not dialog.ok.isEnabled()
    dialog.memo.setPlainText(" 一\n二 ")
    assert dialog.values() == ("A-B_1", "", "一\n二") and dialog.ok.isEnabled()


def test_identity():
    assert identity("Walk", {}) == "ID: Walk" and identity("Walk", dict(memo="一\n二")) == "ID: Walk\n一\n二"
    assert identity("Walk", dict(memo="行\n"*40)).count("\n") == MEMO_LINES+1


def test_animation_lists(win, monkeypatch, qtbot):
    assert win.load("Hero")
    line = win.timeline
    assert items(line.names) == [("基本姿勢", None, None), ("Idle", "Idle", "ID: Idle"), ("歩く", "Walk", "ID: Walk\n右向き\n60 f")]
    assert [win.animations.item(i).text().split()[0] for i in range(3)] == ["基本姿勢", "Idle", "歩く"]
    assert win.animations.item(2).toolTip() == "ID: Walk\n右向き\n60 f"
    assert line.names.toolTip() == MOTIONS
    win.animations.itemClicked.emit(win.animations.item(2))
    assert win.session.animation == "Walk" and line.names.toolTip() == "ID: Walk\n右向き\n60 f"
    options = Options(win, win.session.doc)
    qtbot.addWidget(options)
    assert options.selection() == ["Idle", "Walk"] and options.choices.item(1).text() == "歩く"
    seen = []
    fill(monkeypatch, "Walk", "歩行", "", seen=seen)
    line.run("rename")
    assert seen == [("Walk", "歩く", "右向き\n60 f")] and line.names.currentText() == "歩行" and len(win.session.undo_stack) == 1
    assert "memo" not in win.session.doc.animations["Walk"]
    line.run("rename")
    assert len(win.session.undo_stack) == 1                 # 同じ内容なら記録しない
    fill(monkeypatch, "Run", "走る", "速い")
    line.run("rename")
    assert win.session.animation == "Run" and len(win.session.undo_stack) == 2 and "Walk" not in win.session.doc.animations
    fill(monkeypatch, "Run2", "", "速い", seen=seen)
    line.run("duplicate")
    assert seen[-1] == ("", "", "速い") and win.session.animation == "Run2" and line.names.currentText() == "Run2"
    fill(monkeypatch, "Jump", "跳ぶ", "一回", frames="30")
    line.run("create")
    made = win.session.doc.animations["Jump"]
    assert (made["name"], made["memo"], made["durationFrames"]) == ("跳ぶ", "一回", 30) and line.names.currentText() == "跳ぶ"


def test_reserved_id_is_refused(win, monkeypatch):
    assert win.load("Hero")
    seen = []

    def run(dialog):
        for key in ("CON", "walk", "New"):
            dialog.key.setText(key)
            seen.append(dialog.ok.isEnabled())
        return 0

    monkeypatch.setattr(NameDialog, "exec", run)
    win.timeline.run("create")
    assert seen == [False, False, True] and not win.session.dirty


def test_behavior_lists(win, monkeypatch, qtbot, root):
    assert win.load("Fire")
    tree = win.behaviors
    row = tree.topLevelItem(0)
    assert row.text(0).startswith("燃える ") and row.toolTip(0) == "ID: Burn\nずっと続く"
    assert tree.topLevelItem(1).text(0).startswith("Pop ") and tree.topLevelItem(1).toolTip(0) == "ID: Pop"
    win.session.show_behavior("Burn", "Main")
    win.refresh()
    assert "燃える" in win.context_label.text()
    motion = win.behavior_settings.motion
    assert items(motion)[1] == ("消える", "Fade", "ID: Fade\nだんだん薄く")
    options = Options(win, win.session.doc, True)
    qtbot.addWidget(options)
    assert items(options.anim)[0] == ("挙動　燃える", ("behavior", "Burn"), "ID: Burn\nずっと続く")
    assert options.anim.toolTip() == "ID: Burn\nずっと続く"
    options.anim.setCurrentIndex(2)
    assert options.anim.toolTip() == "ID: Fade\nだんだん薄く"
    seen = []
    fill(monkeypatch, "Blaze", "猛火", "#ff0000", seen=seen)
    tree.run("rename", "Burn")
    assert seen == [("Burn", "燃える", "ずっと続く")] and len(win.session.undo_stack) == 1
    fill(monkeypatch, "Blaze", "猛火", "#ff0000")
    tree.run("rename", "Blaze")
    assert len(win.session.undo_stack) == 1
    fill(monkeypatch, "Copy", "", "")
    tree.run("copy", "Blaze")
    assert win.save()
    first, _, last = data(root, "Fire/Fire.json")["behaviors"]
    assert list(first)[:4] == ["id", "name", "memo", "duration"] and first["memo"] == "#ff0000"      # 色とみなして直さない
    assert last["id"] == "Copy" and not {"name", "memo"} & last.keys()


def test_palette_memo(win, monkeypatch, root):
    assert win.load("Hero")
    win.show_palettes()
    dialog = win.palette_window
    assert dialog.names.item(0).toolTip() == "ID: BW\n2 色だけ"
    assert win.binding.itemData(1, TIP) == "ID: BW\n2 色だけ"
    seen = []
    fill(monkeypatch, "BW", "白黒", "白と黒", seen=seen)
    dialog.change("RenamePalette")
    assert seen == [("BW", "白黒", "2 色だけ")] and dialog.names.currentItem().toolTip() == "ID: BW\n白と黒"
    dialog.change("undo")
    assert not win.project.dirty and dialog.names.currentItem().toolTip() == "ID: BW\n2 色だけ"
    dialog.change("redo")
    fill(monkeypatch, "New", "", "新しい")
    dialog.change("CreatePalette")
    assert dialog.names.currentItem().toolTip() == "ID: New\n新しい"
    assert win.save_project() and data(root, "Palettes/New.json")["memo"] == "新しい" and data(root, "Palettes/BW.json")["memo"] == "白と黒"
    monkeypatch.setattr(dialog, "agree", lambda paths: True)
    dialog.reload("BW")
    fill(monkeypatch, "Mono", "単色", "")
    dialog.change("RenamePalette")
    assert "memo" not in data(root, "Palettes/Mono.json")
    dialog.change("undo")
    assert data(root, "Palettes/BW.json")["memo"] == "白と黒"


def test_rows_show_tips(win, qtbot):
    """一覧と選択欄のどちらでも、ほかの部品と同じ TIPS で示す。"""
    assert win.load("Hero")
    win.show()
    win.show_palettes()
    names = win.timeline.names
    names.showPopup()
    for view, row, text in ((win.palette_window.names, 0, "ID: BW\n2 色だけ"), (names.view(), 2, "ID: Walk\n右向き\n60 f")):
        view.entered.emit(view.model().index(row, 0))
        shown = view.window().findChild(Tips, options=Qt.FindChildOption.FindDirectChildrenOnly).label
        assert shown.isVisible() and shown.text() == text
        QApplication.sendEvent(view.viewport(), QEvent(QEvent.Type.Leave))
        assert not shown.isVisible()
    names.hidePopup()
    win.palette_window.hide()


def test_commands(root):
    store = Storage(root)
    info = cli(root, "info", "Fire")
    assert [(b["id"], b.get("displayName"), b.get("memo")) for b in info["behaviors"]] == [("Burn", "燃える", "ずっと続く"), ("Pop", None, None)]
    cli(root, "info", "Fire", "--full")
    assert cli(root, "palette", "BW")["palette"]["memo"] == "2 色だけ"
    apply(store, "Hero", ops(dict(type="DuplicateAnimation", animation="Walk", newName="Two"),
                             dict(type="SetAnimationDescription", animation="Walk", name="")), {})
    assert "name" not in data(root, "Hero/Animations/Two.json") and data(root, "Hero/Animations/Two.json")["memo"] == "右向き\n60 f"
    walk = data(root, "Hero/Animations/Walk.json")
    assert "name" not in walk and list(walk)[:3] == ["type", "formatVersion", "memo"]
    apply(store, "Fire", ops(dict(type="DuplicateBehavior", behaviorId="Burn", newId="Two"),
                             dict(type="SetBehavior", behaviorId="Burn", values=dict(name="", memo=""))), {})
    first, _, last = data(root, "Fire/Fire.json")["behaviors"]
    assert not {"name", "memo"} & first.keys() and "name" not in last and last["memo"] == "ずっと続く"
    for target, bad in (("Hero", dict(type="SetAnimationDescription", animation="Walk")),
                        ("Hero", dict(type="SetAnimationDescription", animation="None", name="a")),
                        ("Hero", dict(type="SetAnimationDescription", animation="Walk", name="a\nb")),
                        ("Fire", dict(type="SetBehavior", behaviorId="Burn", values=dict(memo="あ"*1001))),
                        (".", dict(type="SetPaletteMemo", palette="None", memo="a")),
                        (".", dict(type="SetPaletteMemo", palette="BW", memo="あ"*1001))):
        with pytest.raises(Problem):
            apply(store, target, ops(bad), {})
