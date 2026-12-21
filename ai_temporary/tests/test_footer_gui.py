"""一覧の行の高さ、キャンバス下部の情報、カーソル位置の表示を確認する。"""

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QPushButton

from sprite_master.adapters.storage import Storage
from sprite_master.gui.panels import short_name
from sprite_master.gui.tips import message
from test_p2 import work
from test_p3_gui import window


def move(canvas, pos):
    QApplication.sendEvent(canvas, QMouseEvent(QEvent.Type.MouseMove, QPointF(pos), canvas.mapToGlobal(QPointF(pos)),
                                               Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                                               Qt.KeyboardModifier.NoModifier))


def test_rows_are_low_but_hold_the_text(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        for rows in (win.image_list, win.animations):
            height = rows.sizeHintForRow(0)
            assert rows.fontMetrics().height()+4 <= height <= 26


def test_long_names_are_shortened():
    assert short_name("Crest1") == "Crest1.png"
    assert short_name("CrestBase") == "CrestB…"


def test_footer(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show()
        QApplication.processEvents()
        image, preview = win.columns.widget(1), win.columns.widget(2)
        assert win.session.image in message(win.file_label)
        assert win.canvas_picker.currentText() == "{}×{}".format(*win.preview.canvas_size())
        assert "×" not in win.preview_zoom_picker.toolTip()
        for pane, canvas, items in ((image, win.canvas, [win.file_label]),
                                    (preview, win.preview, [win.canvas_picker, win.preview_zoom_picker])):
            below = canvas.mapTo(pane, QPoint(0, canvas.height())).y()
            left = [w.mapTo(pane, QPoint()).x() for w in items]
            assert all(w.mapTo(pane, QPoint()).y() >= below for w in items) and left == sorted(left)
            picker = canvas.grid_picker
            assert picker.mapTo(pane, QPoint(picker.width(), 0)).x() >= pane.width()-14
            assert picker.width() < pane.width()/5
        # 列が最も狭いレイアウトでも、倍率とグリッドの間に 4 つのボタンが収まる
        for mode in (1, 2, 3):
            win.layout_mode(mode)
            QApplication.processEvents()
            buttons = [b for b in preview.findChildren(QPushButton) if b.text() in ("等倍", "全体", "選択", "中央")]
            assert [b.text() for b in buttons] == ["等倍", "全体", "選択", "中央"]
            row = [win.canvas_picker, win.preview_zoom_picker, *buttons, win.preview.grid_picker]
            spans = [(w.mapTo(preview, QPoint()).x(), w.mapTo(preview, QPoint(w.width(), 0)).x()) for w in row]
            assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:])) and spans[-1][1] <= preview.width()
            assert len({b.width() for b in buttons}) == 1
            below = win.preview.mapTo(preview, QPoint(0, win.preview.height())).y()
            assert all(w.mapTo(preview, QPoint()).y() >= below for w in row)


def test_position_disappears_outside(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show()
        QApplication.processEvents()
        canvas, status = win.canvas, win.statusBar()
        inside = canvas.area().center()
        move(canvas, inside)
        assert status.currentMessage().startswith("X ") and "#" in status.currentMessage()
        QApplication.sendEvent(canvas, QEvent(QEvent.Type.Leave))
        assert status.currentMessage() == win.session.doc.target
        move(canvas, inside)
        move(canvas, canvas.area().topLeft()-QPoint(3, 3))              # 画像の外の余白
        assert status.currentMessage() == win.session.doc.target
        # 位置の代わりに出ている結果やエラーは消さない
        move(canvas, inside)
        status.showMessage("保存しました")
        QApplication.sendEvent(canvas, QEvent(QEvent.Type.Leave))
        assert status.currentMessage() == "保存しました"


def test_used_colors_only_with_image(work, qtbot):
    """編集中の画像がなければ、選べる色のない使用色の欄を隠す。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show()
        assert win.session.image and win.used.isVisible() and win.used.count() > 1
        win.select(None)
        assert win.session.image is None and not win.used.isVisible() and win.binding.isVisible()
        assert not win.context_label.text().rstrip().endswith("/")
        win.image_list.setCurrentRow(0)
        win.image_selected(0)
        assert win.session.image and win.used.isVisible() and win.used.count() > 1
        win.close_tab(0)
        assert win.session is None and not win.used.isVisible()
