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
