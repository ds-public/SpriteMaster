"""プレビューの描き直しを待つ間も、前の絵が残ることを確認する。"""

from sprite_master.adapters.storage import Storage
from test_p2 import work
from test_p3 import BLUE, RED
from test_p3_gui import window


def test_keeps_last_picture_while_drawing(work, qtbot):
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        p = win.preview
        fill = dict(type="ClearImage", image="Dot")
        ready = lambda: p.job is None and p.cache and p.cache[0] == p.serial
        win.operate(dict(fill, color=RED))
        qtbot.waitUntil(ready)
        p.zoom_to("image")                  # 試験用の画像は小さく、画面の外にあることがある
        spot = p.screen(p.cache[1].items[0].corners.mean(axis=0)).toPoint()
        assert p.rect().contains(spot)
        before = p.grab().toImage()
        assert before.pixelColor(spot).name() == "#ff0000"
        win.operate(dict(fill, color=BLUE))
        # まだ新しい絵を受け取っていない
        assert p.job and p.cache[0] != p.serial and p.grab().toImage() == before
        qtbot.waitUntil(ready)
        assert p.grab().toImage().pixelColor(spot).name() == "#0000ff"
        # 別のデータに切り替えたときは、前のデータの絵を残さない
        win.load("Pair")
        assert p.cache is None or p.cache[0] == p.serial


def test_plain_playback(work, qtbot):
    """「絵だけ再生」では、再生中だけ、黒い背景に絵だけを示す。"""
    with Storage(work).editor() as store:
        win = window(store, qtbot)
        p, panel, name = win.preview, win.timeline, "Move"
        assert panel.plain.isChecked() and not panel.plain.isEnabled()
        assert win.operate([dict(type="CreateAnimation", animation=name, durationFrames=600),
                            dict(type="SetKey", animation=name, elementId="Dot", property="position", key=dict(frame=0, x=0, y=0, ease="Linear")),
                            dict(type="ClearImage", image="Dot", color=RED)])
        panel.select_animation(panel.names.findData(name))
        win.select("Dot")
        p.grid, p.safe_margin = 8, 10
        p.zoom_to("image")
        ready = lambda: p.job is None and p.cache and p.cache[0] == p.serial

        def colors():
            image = p.grab().toImage()
            return {image.pixelColor(x, y).name() for x in range(0, image.width(), 2) for y in range(image.height())}

        qtbot.waitUntil(ready)
        assert panel.plain.isEnabled() and len(colors()) > 2
        panel.run("play")
        panel.timer.stop()                  # 絵を比べる間、時刻を止める
        qtbot.waitUntil(ready)
        assert p.bare and colors() == {"#000000", "#ff0000"}
        panel.plain.click()
        assert not p.bare and len(colors()) > 2
        panel.plain.click()
        assert colors() == {"#000000", "#ff0000"}
        win.bg.setCurrentText("白")         # 選んだ背景は残す
        qtbot.waitUntil(ready)
        assert "#ffffff" in colors()
        win.bg.setCurrentText("自動背景")
        panel.run("play")
        qtbot.waitUntil(ready)
        assert not win.session.playing and not p.bare and len(colors()) > 2
