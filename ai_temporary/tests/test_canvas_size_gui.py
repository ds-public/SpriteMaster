"""プレビューの解像度の切り替えと、プロジェクト設定の入力画面を確認する。"""

import json
from pathlib import Path
import shutil

import numpy as np
from PySide6.QtCore import QRectF
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit
import pytest

from sprite_master.adapters.storage import Storage
from sprite_master.application.playback import Playback
from sprite_master.gui import project_settings as module
from sprite_master.gui.tips import message
from test_p2 import work
from test_p3_gui import window

SAMPLE = Path(__file__).parents[2]/"Samples"/"Standard"/"Character"


def art(win):
    pixels = win.preview.frame()
    ys, xs = np.nonzero(pixels[..., 3])
    return pixels[ys.min():ys.max()+1, xs.min():xs.max()+1], pixels.shape


def pick(win, text):
    picker = win.canvas_picker
    index = picker.findText(text)
    picker.setCurrentIndex(index)
    picker.activated.emit(index)


def test_presets_change_only_the_canvas(work, qtbot):
    shutil.copytree(SAMPLE, work/"Character")
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        assert win.load("Character")
        win.show()
        QApplication.processEvents()
        picker = win.canvas_picker
        names = [picker.itemText(i) for i in range(picker.count())]
        assert names == ["2560×1440", "1920×1080", "960×540", "640×360", "480×270", "384×216", "320×180",
                         "240×135", "192×108", "カスタム…"]
        assert picker.currentText() == "1920×1080"
        before, _ = art(win)
        definition = win.session.doc.definition
        for name in names[:-1]:
            pick(win, name)
            size = tuple(map(int, name.split("×")))
            pixels, shape = art(win)
            assert win.preview.canvas_size() == size and shape[1::-1] == size and picker.currentText() == name
            if pixels.shape == before.shape:
                assert np.array_equal(pixels, before)
            else:
                assert min(size) < max(before.shape)        # キャンバスより大きい絵は、端が切れる
        assert win.session.doc.definition == definition and not win.session.dirty and not win.session.undo_stack
        assert win.project.dirty and not (work/f"{work.name}.sm.json").exists()
        assert win.save_project()
        assert json.loads((work/f"{work.name}.sm.json").read_bytes())["preview"] == dict(width=192, height=108)
    with Storage(work).editor() as store:
        assert window(store, qtbot).canvas_picker.currentText() == "192×108"


def test_view_keeps_the_place(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        win.show()
        p = win.preview
        p.zoom_at(16)
        p.set_view(16, np.array([970., 530.]), QRectF(p.rect()).center())
        pick(win, "640×360")
        assert p.zoom == 16
        assert np.allclose(p.logical(QRectF(p.rect()).center()), (330, 170), atol=.1)


def test_custom_size(work, qtbot, monkeypatch):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        seen = []

        def accept(dialog):
            x, y = dialog.findChildren(module.QSpinBox)
            seen.append((x.minimum(), x.maximum(), y.minimum(), y.maximum()))
            x.setValue(700)
            y.setValue(900)
            return 1
        monkeypatch.setattr(QDialog, "exec", accept)
        pick(win, module.CUSTOM)
        assert seen == [(64, 2560, 64, 2560)]
        assert win.preview.canvas_size() == (700, 900) and win.canvas_picker.currentText() == "700×900"
        monkeypatch.setattr(QDialog, "exec", lambda dialog: 0)
        pick(win, module.CUSTOM)
        assert win.preview.canvas_size() == (700, 900) and win.canvas_picker.currentText() == "700×900"
        assert "配置データは変わりません" in message(win.canvas_picker)


def test_origin_keeps_its_place():
    play = Playback(None)
    play.move_origin((1920, 270), (1920, 1080))
    play.trail = [(0., 960., 540.)]
    play.fit_canvas((192, 108))
    assert play.origin == pytest.approx((192, 27)) and play.trail[0][1:] == pytest.approx((96, 54))
    play.fit_canvas((1920, 1080))
    assert play.origin == pytest.approx((1920, 270))


def test_settings_have_no_raw_json(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        dialog = module.SettingsDialog(win, {})
        qtbot.addWidget(dialog)
        assert not dialog.findChildren(QPlainTextEdit)
        assert dialog.values() == {}                    # 開いて OK を押しただけでは何も書き足さない
        dialog.fields["preview", "width"].setValue(640)
        assert dialog.values() == dict(preview=dict(width=640, height=1080))
        ok = dialog.buttons.button(module.QDialogButtonBox.StandardButton.Ok)
        dialog.fields["limits", "maxAtlasReadDimension"].setValue(1024)
        assert not ok.isEnabled() and "読み込み上限" in dialog.notice.text()
        dialog.fields["limits", "maxAtlasReadDimension"].setValue(4096)
        dialog.fields["defaults", "imageWidth"].setValue(12)
        assert not ok.isEnabled()


def test_settings_cover_the_schema_and_keep_values(work, qtbot):
    saved = dict(preview=dict(width=8, height=3000, scale=100, pixelSnap=False, filter="Bilinear"), atlasSizeMode="PowerOfTwo",
                 limits=dict(maxElements=9), defaults=dict(palette="Gone", paletteMode="Nearest", animationEase="InQuad"))
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        dialog = module.SettingsDialog(win, saved)
        qtbot.addWidget(dialog)
        assert dialog.values() == saved                 # 範囲の外の値や見つからないパレットも、勝手に変えない
    schema = json.loads(Path("sprite_master/schema/Project.schema.json").read_text(encoding="utf-8"))["properties"]
    paths = {(k, n) for k in ("preview", "limits", "defaults") for n in schema[k]["properties"]} | {("name",), ("atlasSizeMode",)}
    assert set(dialog.fields) == paths
