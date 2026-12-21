"""配布候補の負荷・境界・障害検証。"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import errno
from time import perf_counter
import tracemalloc

import numpy as np
import pytest

from sprite_master.adapters import delivery
from sprite_master.adapters.storage import Storage
from sprite_master.adapters.png_io import encode
from sprite_master.application.sessions import Session
from sprite_master.application.editing import open_session, save_session
from sprite_master.application.exporting import export
from sprite_master.application.history import Budget
from sprite_master.application.verification import times
from sprite_master.core.scene import Scene
from sprite_master.core.rendering import draw, BUDGET
from test_p2 import work, fixture
from test_p3 import PIXEL, RED, BLUE


def test_limits():
    a = Session(fixture("Mini"))
    for i in range(101):
        a.change([dict(PIXEL, color=BLUE if i % 2 else RED)], None)
        assert len(a.entries()) == min(100, i+1)
    for _ in range(100):
        a.history()
    assert tuple(a.pixels[0, 0]) == (255, 0, 0, 255)
    assert len(times(dict(durationFrames=216000, tracks=[]), "all-frames")) == 216001


def test_large(work):
    start = perf_counter()
    config = '{"type":"Project","formatVersion":1,"limits":{"maxImageWidth":4096,"maxImageHeight":4096}}'
    (work/"SpriteMaster.json").write_text(config, encoding="utf-8")
    path = work/"Mini/Elements/Dot.png"
    path.write_bytes(encode(np.zeros((4096, 4096, 4), np.uint8)))
    with Storage(work).editor() as store:
        budget = Budget()
        a = open_session(store, "Mini")
        a.budget = budget
        budget.tabs.add(a)
        b = Session(a.doc, budget)
        for i, tab in enumerate([a, b, a, b]):
            tab.change([dict(type="ClearImage", image="Dot", color=BLUE if i < 2 else RED)], None)
            assert budget.used == (i+1)*(128 << 20)
        a.change([dict(PIXEL, color=BLUE)], None)
        assert budget.used == (384 << 20)+8
        assert len(a.entries()) == len(b.entries()) == 2
        a.history()
        assert tuple(a.pixels[0, 0]) == (255, 0, 0, 255)
        a.history(True)
        save_session(store, a)
        assert np.array_equal(store.read("Mini").images["Dot"], a.pixels)
    print("4096 edit/save s", round(perf_counter()-start, 3))


@pytest.mark.parametrize("depth", [32, 128])
def test_depth(depth):
    doc = fixture("Mini")
    nodes = [dict(doc.elements[0], id=str(i), parentId=str(i-1) if i else None) for i in range(depth)]
    doc = replace(doc, definition=dict(doc.definition, elements=nodes)).check()
    start = perf_counter()
    for _ in range(10):
        draw(Scene(doc, 384, 216))
    print("depth", depth, "mean ms", round((perf_counter()-start)*100, 3))


def test_buffers():
    doc = fixture("Mini")
    node = dict(doc.elements[0], size=dict(width=2048, height=2048))
    scene = Scene(replace(doc, definition=dict(doc.definition, elements=[node], useGroupOpacity=True)), 2048, 2048)
    tracemalloc.start()
    try:
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: draw(scene, linear=True, opacity=.5), range(2)))
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert np.array_equal(*results)
    output = sum(a.nbytes for a in results)
    print("peak bytes", peak, "outputs", output, "other", peak-output)
    assert peak-output <= BUDGET


def test_full_disk(work, monkeypatch):
    original = delivery.replace

    def full(path, data):
        if path.name == "ExportTransaction.json" and b"Committed" in data:
            raise OSError(errno.ENOSPC, "容量不足")
        original(path, data)

    monkeypatch.setattr(delivery, "replace", full)
    out = work/"Build/Mini"
    with pytest.raises(OSError) as exc:
        export(Storage(work), "Mini", dict(format="atlas", output=str(out)), [], [])
    assert exc.value.errno == errno.ENOSPC
    assert not list(out.glob("*")) and not delivery.manifest(work, out).exists()
