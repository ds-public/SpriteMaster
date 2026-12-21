"""P8c の速度測定と見本画像。試験としては収集されない。

    python ai_temporary/tests/bench_p8.py speed [CPU の割り当て（16 進）]
    python ai_temporary/tests/bench_p8.py samples 出力フォルダ
    python ai_temporary/tests/bench_p8.py gui
"""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).parents[2]))

import numpy as np
from PIL import Image

from sprite_master.core.particle_scene import ParticleScene
from sprite_master.core.particles import Player
from sprite_master.core.rendering import draw
from sprite_master.core.scene import Scene
from test_p8 import build, campfire
from test_p8_render import composite


def scattered(n, w, h):
    """粒子を画面全体に散らし、測定中は数が変わらないようにする。"""
    return build({"emission": dict(startTime=0, endTime=0, rate=0, bursts=[dict(time=0, count=n)]),
                 "shape": dict(type="Rectangle", width=w, height=h), "initial.lifetime": 5,
                 "initial.rotation": dict(min=0, max=360), "elementId": "Flame", "initial.speed": 5,
                 "forces.drag": 1, "initial.color": dict(min="#80FFFFFF", max="#FFFF8000")})


def speed(mask=None):
    if mask:
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        if not kernel.SetProcessAffinityMask(ctypes.c_void_p(kernel.GetCurrentProcess()), ctypes.c_size_t(int(mask, 16))):
            raise OSError("CPU の割り当てに失敗しました")
    print("screen particles filter ms(p50) ms(p95) old-ms(p50)")
    for w, h in ((384, 216), (1920, 1080)):
        for n in (100, 500, 1000, 2000):
            doc = scattered(n, w, h)
            player = Player(doc)
            for linear in (False, True):
                times = []
                for i in range(35):
                    start = perf_counter()
                    scene = ParticleScene(player, .5+i/60, w, h)
                    draw(scene, linear=linear, additive=None)
                    times.append((perf_counter()-start)*1000)
                old = []
                same = composite(scene, (w/2, h/2))
                for i in range(5):
                    start = perf_counter()
                    draw(Scene(same, w, h), linear=linear, additive=True)
                    old.append((perf_counter()-start)*1000)
                print(f"{w}x{h}", n, "Bilinear" if linear else "Nearest",
                      *(round(v, 1) for v in (*np.percentile(times[5:], [50, 95]), np.median(old))), flush=True)


def art(rows, colors):
    table = {".": (0, 0, 0, 0)} | {k: tuple(bytes.fromhex(v)) for k, v in colors.items()}
    return np.array([[table[c] for c in row] for row in rows], np.uint8)


FIRE = dict(a="FFFFE0FF", b="FFD040FF", c="FF8020E0", d="D0301090")
FLAME1 = art([
    "................", ".......d........", ".......dd.......", "......dcd.......", "......dccd......",
    ".....dcccd......", ".....dcbccd.....", "....dccbbcd.....", "....dcbbbccd....", "...dccbabbcd....",
    "...dcbbaabccd...", "...dcbaaabbcd...", "...dcbaaaabcd...", "....dcbaabcd....", ".....dcccccd....", "................"], FIRE)
PUFF = art(["..dddd..", ".dccccd.", "dccbbccd", "dcbbbbcd", "dcbbbbcd", "dccbbccd", ".dccccd.", "..dddd.."],
           dict(b="B0B0B8C0", c="90909890", d="70707840"))
STAR = art(["........", "...d....", "..dcd...", ".dcbcccd", ".dcbcccd", "..dcd...", "...d....", "........"],
           dict(b="FFFFFFFF", c="FFE080FF", d="FF902090"))


def samples(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    doc = campfire()
    doc = replace(doc, images=dict(Flame1=FLAME1, Flame2=FLAME1[:, ::-1].copy(), Spark=STAR, Puff=PUFF))
    data = deepcopy(doc.definition)
    data["elements"].append(dict(doc.nodes["Spark"], id="Puff", image="Puff"))
    burn, pop = data["behaviors"]
    mixed = deepcopy(burn)
    mixed["id"] = "BurnSmoke"
    smoke = deepcopy(burn["emitters"][0])
    smoke.update(id="Smoke", elementId="Puff", blendMode="Alpha", animation=None, offset=dict(x=0, y=14),
                 colorOverLife=[dict(time=0, value="#00FFFFFF"), dict(time=.3, value="#C0FFFFFF"), dict(time=1, value="#00FFFFFF")],
                 scaleOverLife=[dict(time=0, value=1), dict(time=1, value=2.5)])
    smoke["emission"]["rate"] = 8
    smoke["initial"].update(lifetime=dict(min=1, max=1.5), color=dict(min="#FFFFFFFF", max="#FFFFFFFF"))
    smoke["forces"]["gravity"] = dict(x=12, y=10)
    mixed["emitters"].insert(0, smoke)
    swirl = deepcopy(pop)
    swirl.update(id="Swirl", duration=1, loop=True)
    e = swirl["emitters"][0]
    e.update(shape=dict(type="Circle", innerRadius=34, radius=38), orientation="Velocity",
             emission=dict(startTime=0, endTime=None, rate=40, bursts=[]))
    e["initial"].update(lifetime=dict(min=1, max=1.2), speed=dict(min=0, max=0))
    e["forces"] = dict(gravity=dict(x=0, y=0), drag=dict(min=.5, max=.5), radialAcceleration=dict(min=-90, max=-90),
                       tangentialAcceleration=dict(min=90, max=90))
    data["behaviors"] += [mixed, swirl]
    doc = replace(doc, definition=data)
    from sprite_master.core.particles import validate
    print(validate(doc))
    for name, origin, step, count in (("Burn", (48, 24), 6, 10), ("BurnSmoke", (48, 24), 6, 10),
                                      ("Pop", (48, 56), 4, 10), ("Swirl", (48, 48), 6, 10)):
        player = Player(doc, name, seed=7)

        def shot(t):
            return draw(ParticleScene(player, t, 96, 96, 2, origin=origin), additive=None, background=(24, 28, 40, 255))

        cells = [shot(i*step/60) for i in range(count)]
        gap = np.full((192, 4, 4), 90, np.uint8)
        gap[..., 3] = 255
        rows = [np.hstack([p for c in cells[i:i+5] for p in (c, gap)]) for i in (0, 5)]
        line = np.full((4, rows[0].shape[1], 4), gap[0, 0], np.uint8)
        Image.fromarray(np.vstack([rows[0], line, rows[1]])).save(folder/f"{name}.png")
        end = player.finish() or 2*player.behavior["duration"]
        frames = [Image.fromarray(shot(t)).convert("RGB") for t in np.arange(0, end, 1/30)]
        frames[0].save(folder/f"{name}.gif", save_all=True, append_images=frames[1:], duration=33, loop=0)
        print(name, "seed", player.seed, "estimate", player.estimate, "step", step)


def gui():
    """実際の画面で 3 秒ずつ再生し、新しいコマが表示された間隔を測る。"""
    from tempfile import TemporaryDirectory
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    from sprite_master.adapters.storage import Storage
    from sprite_master.application.editing import open_session, save_session
    from sprite_master.gui.window import Window

    app = QApplication([])

    def wait(ms):
        # QTest.qWait は計算スレッドを止めるため、アプリと同じイベントループを使う。
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    print("screen:", app.primaryScreen().size().toTuple(), app.platformName())
    print("particles frames/s interval(p50) interval(p95) clock-error(s)")
    with TemporaryDirectory() as folder:
        store = Storage(Path(folder))
        for n in (100, 500, 1000, 2000):
            doc = scattered(n, 1920, 1080)
            store.create(store.blank(f"N{n}", "Particle"))
            session = open_session(store, f"N{n}")
            session.doc = replace(session.doc, definition=doc.definition, images=doc.images, animations=doc.animations)
            save_session(store, session, False)
        with store.editor() as storage:
            win = Window(storage)
            win.show()
            win.layout_mode(3)
            for n in (100, 500, 1000, 2000):
                win.load(f"N{n}")
                wait(500)
                win.playback.restart()
                shown = []
                connection = win.preview.drawn.connect(lambda: shown.append(perf_counter()))
                start, clock = perf_counter(), win.session.play.time
                wait(3000)
                gone = perf_counter()-start
                error = win.session.play.time-clock-gone
                win.preview.drawn.disconnect(connection)
                gaps = np.diff(shown)*1000
                print(n, round(len(shown)/gone, 1), *(round(v, 1) for v in np.percentile(gaps, [50, 95])), round(error, 3),
                      flush=True)
                win.close_tab(0)
            win.close()


if __name__ == "__main__":
    {"speed": speed, "samples": samples, "gui": gui}[sys.argv[1]](*sys.argv[2:])
