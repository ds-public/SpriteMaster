"""ボタン、チェックボックス、選択欄の説明を確認する。"""

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QLabel, QPushButton

from sprite_master.adapters.storage import Storage
from sprite_master.gui import catalog, help as help_module, start, tips
from sprite_master.gui.color_picker import ColorPicker
from sprite_master.gui.importing import ImportDialog
from sprite_master.gui.output import Options
from sprite_master.gui.palette import PaletteDialog
from sprite_master.gui.tips import Tips, message
from test_p2 import work
from test_p3_gui import window


def controls(root):
    return [w for kind in (QPushButton, QCheckBox, QComboBox) for w in root.findChildren(kind)]


def missing(root):
    return [(type(w).__name__, w.text() if hasattr(w, "text") else w.itemText(0), w.objectName())
            for w in controls(root) if not w.toolTip()]


def tips_of(root):
    return root.findChild(Tips)


def enter(widget):
    QApplication.sendEvent(widget, QEvent(QEvent.Type.Enter))


def leave(widget):
    QApplication.sendEvent(widget, QEvent(QEvent.Type.Leave))


def test_every_control_in_window(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        assert len(controls(win)) > 100 and missing(win) == []
        close = win.tabs.tabButton(0, win.tabs.ButtonPosition.RightSide) or win.tabs.tabButton(0, win.tabs.ButtonPosition.LeftSide)
        assert "閉じ" in close.toolTip()
        # 同じ名前でも、場所に合う説明になる
        assert "1/60" in next(b for b in win.playback.findChildren(QPushButton) if b.text() == "▶").toolTip()
        assert "選んだ範囲" in next(b for b in win.columns.widget(1).findChildren(QPushButton) if b.text() == "左右").toolTip()
        assert "子の要素" in win.inspector.checks["flipX"].toolTip()


def test_dialogs(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        doc = win.session.doc
        dialogs = [ImportDialog(win, "a.png", (8, 8), [], 2), Options(win, doc), Options(win, doc, True),
                   Options(win, doc, targets=[doc.target]), PaletteDialog(win), start.RootDialog([str(work)]),
                   help_module.About(win), help_module.License(win)]
        for dialog in dialogs:
            qtbot.addWidget(dialog)
        opened = []
        monkeypatch.setattr(QDialog, "exec", lambda dialog: opened.append(dialog) or 0)
        catalog.choose(win)
        catalog.create(win)
        help_module.show_errors(win)
        assert len(opened) == 3
        for dialog in dialogs+opened:
            left = [row for row in missing(dialog) if row[1]]        # 色のない空のマスは対象外
            assert left == [], dialog.windowTitle()


def test_color_channels_are_explained(work, qtbot):
    """R・G・B・A と H・S・V の文字に重ねると、共通パレットと色を選ぶ画面のどちらでも意味を示す。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show_palettes()
        picker = ColorPicker(win, "色", "#FF102030", lambda _: None)
        qtbot.addWidget(picker)
        picker.show()
        for dialog in (win.palette_window, picker):
            shown = tips_of(dialog).label
            for name, meaning in dict(R="赤", G="緑", B="青", A="不透明度", H="色相", S="彩度", V="明度").items():
                label = dialog.findChild(QLabel, "channel"+name)
                assert label.text() == name
                enter(label)
                assert shown.isVisible() and shown.text().startswith(meaning+"（")
                leave(label)
                assert not shown.isVisible()
        win.palette_window.hide()


def test_shows_at_once_and_hides(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show()
        shown = tips_of(win).label
        button = win.buttons["新規"]
        enter(button)
        assert shown.isVisible() and shown.text() == button.toolTip()
        assert shown.y() >= button.mapToGlobal(QPoint(0, button.height())).y() or shown.geometry().bottom() < button.mapToGlobal(QPoint(0, 0)).y()
        leave(button)
        assert not shown.isVisible()
        enter(button)
        QApplication.sendEvent(button, QEvent(QEvent.Type.Hide))
        assert not shown.isVisible()


def test_reason_only_while_disabled(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        button = win.buttons["保存"]
        assert not button.isEnabled() and "今は使えません: 未保存の変更がありません" in message(button)
        button.setEnabled(True)
        assert "今は使えません" not in message(button)


def test_switch_is_remembered(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show()
        action = next(a for a in win.layout_menu.actions() if a.text() == "TIPS を表示")
        win.layout_menu.aboutToShow.emit()
        assert action.isChecked()
        action.trigger()
        enter(win.buttons["新規"])
        assert not tips_of(win).label.isVisible()
        assert win.personal.value(tips.KEY, True, bool) is False
        action.trigger()
        assert Tips.enabled and win.personal.value(tips.KEY, False, bool) is True


def test_status_bar_switch_follows_menu(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        box = win.tips_box
        action = next(a for a in win.layout_menu.actions() if a.text() == "TIPS を表示")
        assert box.isChecked()
        box.click()
        win.layout_menu.aboutToShow.emit()
        assert not Tips.enabled and not action.isChecked()
        assert win.personal.value(tips.KEY, True, bool) is False
        assert not window(store, qtbot).tips_box.isChecked()        # 次に開いたときも引き継ぐ
        win.layout_menu.aboutToShow.emit()
        action.trigger()
        assert Tips.enabled and box.isChecked()


def test_mouse_reaches_disabled_buttons(work, qtbot):
    """窓に届いたマウスの移動から、押せないボタンにも説明が出ること。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        with qtbot.waitExposed(win):
            win.show()
        qtbot.wait(100)                      # 表示直後に届く、実際のマウスの位置の通知を先に済ませる
        shown = tips_of(win).label
        for name in ("新規", "保存", "開く"):
            button = win.buttons[name]
            QTest.mouseMove(win.windowHandle(), button.mapTo(win, button.rect().center()))
            qtbot.waitUntil(lambda: shown.isVisible() and shown.text() == message(button), timeout=1000)
        # offscreen は、説明の窓を出すと Leave を落とすことがある。離れたときの動きは実画面で確かめる
        if QApplication.platformName() == "windows":
            QTest.mouseMove(win.windowHandle(), QPoint(3, win.height()//2))
            qtbot.waitUntil(lambda: not shown.isVisible(), timeout=1000)


def test_hidden_while_other_application_is_used(work, qtbot, monkeypatch):
    """他のアプリの使用中に説明の窓を出すと、主画面がダイアログの手前に回り込む。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show_palettes()
        dialog = win.palette_window
        shown = tips_of(dialog).label
        button = next(b for b in dialog.findChildren(QPushButton) if b.text() == "新規")
        enter(button)
        assert shown.isVisible()
        QApplication.instance().applicationStateChanged.emit(Qt.ApplicationState.ApplicationInactive)
        assert not shown.isVisible()
        monkeypatch.setattr(tips, "active", lambda: False)
        enter(button)
        assert not shown.isVisible()
        monkeypatch.undo()
        enter(button)
        assert shown.isVisible()
        dialog.hide()


def test_drawing_tools_are_icons_in_one_row(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        buttons = [win.tools.buttons.button(i) for i in range(9)]
        assert len({b.y() for b in buttons}) == 1 and all(not b.text() and not b.icon().isNull() for b in buttons)
        for i, b in enumerate(buttons):
            name, key = win.tools.itemText(i).split()
            # 文字が出ないため、説明は名前とキーから始める
            assert b.toolTip().startswith(f"{name}（{key}）") and b.accessibleName() == name
            b.click()
            assert win.canvas.tool == win.tools.itemData(i) and b.isChecked()
