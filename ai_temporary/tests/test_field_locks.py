"""位置・サイズなどの項目別ロックが、画面の誤操作だけを防ぎ、AI の操作を止めないことを確認する。"""

import json

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from sprite_master.adapters.storage import Storage
from sprite_master.application.editing import apply, open_session
from sprite_master.core.field_locks import DEFAULT, locked, request
from sprite_master.core.model import Problem
from test_p2 import ops, work
from test_p3_gui import window

ALL = ["position", "size", "anchor", "pivot", "rotation", "scale", "priority"]
KEPT = ["size", "anchor", "pivot", "priority"]
NEW = dict(position=dict(x=3, y=4), size=dict(width=24, height=24), anchor=dict(x=.25, y=.25),
           pivot=dict(x=.75, y=.25), rotation=15, scale=2, priority=5)


def test_ai_ignores_locks(work):
    store = Storage(work)
    session = open_session(store, "Tree")
    session.change([request("Head", ALL)], (100, 100))
    with store.access(write=True):
        (work/"Tree/Editor.json").write_bytes(store.serialize(dict(type="Editor", formatVersion=1) | session.doc.editor, "Editor"))
    assert list(locked(store.read("Tree"), "Head")) == ALL
    assert apply(store, "Tree", ops(dict(type="SetElement", elementId="Head", values=NEW)), {})["committed"]
    after = store.read("Tree")
    assert {name: after.nodes["Head"][name] for name in ALL} == NEW
    assert list(locked(after, "Head")) == ALL               # ロックの状態は、そのまま残す


def test_locks_follow_the_element(work):
    session = open_session(Storage(work), "Tree")
    screen = 100, 100
    session.change([dict(type="AddElement", element=dict(id="One")), request("One", ["position"])], screen)
    session.change([dict(type="RenameElement", elementId="One", newId="Two")], screen)
    session.change([dict(type="DuplicateElement", elementId="Two", newId="Three")], screen)
    assert session.doc.locks["fields"] == {"Two": ["position"], "Three": ["position"]}
    session.change([dict(type="RemoveElement", elementId="Two")], screen, confirm=True)
    assert session.doc.locks["fields"] == {"Three": ["position"]}
    session.history()
    assert "Two" in session.doc.locks["fields"]
    session.change([dict(type="RemoveElement", elementId=key) for key in ("Two", "Three")], screen, confirm=True)
    assert "locks" not in session.doc.editor and locked(session.doc, "Two") == DEFAULT


def test_lock_buttons(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        panel = win.inspector
        state = lambda: [name for name, button in panel.locks.items() if button.isChecked()]
        assert list(panel.locks) == ALL and state() == KEPT          # 記録のない既存の要素
        assert not win.session.dirty
        win.operate(dict(type="AddElement", element=dict(id="Fresh", image="Dot")))
        assert win.session.selected == "Fresh" and state() == KEPT
        enabled = {name for (name, _), field in panel.fields.items() if field.isEnabled()}
        assert enabled == {"position", "rotation", "scale"}
        assert "ロック中" in panel.locks["size"].toolTip()
        for name in KEPT:
            qtbot.mouseClick(panel.locks[name], Qt.MouseButton.LeftButton)
        assert state() == [] and panel.fields["size", "width"].isEnabled()
        qtbot.mouseClick(panel.locks["position"], Qt.MouseButton.LeftButton)
        assert state() == ["position"] and not panel.fields["position", "x"].isEnabled()
        win.undo()
        assert state() == []
        win.redo()
        assert win.save()
        # プレビューのドラッグでも動かない
        before = win.session.doc.nodes["Fresh"]["position"]
        win.preview.press = QPointF(100, 100), "Fresh", False
        with pytest.raises(Problem, match="位置はロック中"):
            win.preview.drag(QPointF(160, 100))
        win.preview.cancel()
        assert win.session.doc.nodes["Fresh"]["position"] == before
        assert json.loads((work/"Mini/Editor.json").read_bytes())["locks"]["fields"] == {"Fresh": ["position"]}
        win.close_tab(0)
        win.load("Mini")
        win.select("Fresh")
        assert state() == ["position"]


def test_first_image_sets_the_size(work, qtbot):
    """サイズをロックしたままでも、画像のない要素へ割り当てると寸法が入る。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.operate(dict(type="AddElement", element=dict(id="Bone")))
        win.image_selected(0)
        win.assign()
        assert win.session.doc.nodes["Bone"]["size"] == dict(width=8, height=8)


def test_wheel_changes_nothing(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.operate(request(win.session.selected, []))
        before = win.session.doc.nodes[win.session.selected]
        for field in (*win.inspector.fields.values(), win.inspector.image):
            field.setFocus()
            spot = QPointF(5, 5)
            QApplication.sendEvent(field, QWheelEvent(
                spot, field.mapToGlobal(spot), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
        win.inspector.commit()
        assert win.session.doc.nodes[win.session.selected] == before


def test_keys_are_not_locked(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        key = win.session.selected
        win.operate(request(key, ["position"]))
        win.operate(dict(type="CreateAnimation", animation="Move"))
        win.timeline.select_animation(1)
        assert win.session.animation == "Move" and not win.inspector.locks["position"].isEnabled()
        win.session.stage_pose(key, dict(position=dict(x=9, y=9)))
        win.session.commit(True)
        assert win.session.doc.animations["Move"]["tracks"][0]["position"]
