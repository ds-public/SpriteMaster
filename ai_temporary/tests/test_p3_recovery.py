"""複数の Editor と PNG を含む変更の再開・競合を調べる。"""

import numpy as np
import pytest

from sprite_master.adapters import batch
from sprite_master.adapters.transactions import save_files, recover
from sprite_master.adapters.storage import Storage
from sprite_master.adapters.workspace import inventory
from sprite_master.adapters.png_io import encode, decode
from sprite_master.application.editing import apply, open_session, save_session
from sprite_master.core.model import Problem
from test_p2 import ops, work
from test_p3 import CREATE, BIND


def test_dimensions():
    for width, valid in [(8, True), (9, False), (16, True), (24, False)]:
        raw = encode(np.zeros((8, width, 4), np.uint8))
        if valid:
            assert decode(raw, {"maxImageWidth": 16}).shape == (8, width, 4)
        else:
            with pytest.raises(Problem):
                decode(raw, {"maxImageWidth": 16})


def test_input_change(work):
    path = work/"incoming.png"
    path.write_bytes(encode(np.zeros((8, 8, 4), np.uint8)))
    with Storage(work).editor() as storage:
        tab = open_session(storage, "Mini")
        tab.change([dict(type="ImportImage", source=str(path), image="New")], None)
        path.write_bytes(b"external")
        with pytest.raises(Problem) as failure:
            save_session(storage, tab)
        assert failure.value.status == 6 and tab.dirty and "New" not in storage.read("Mini").images


@pytest.mark.parametrize("phase", ["Prepared", "Applying", "Applied", "Committed"])
def test_interrupt(work, monkeypatch, phase):
    storage = Storage(work)
    apply(storage, ".", ops(CREATE), {})
    for target in ("Pair", "Other/Pair"):
        apply(storage, target, ops(BIND), {})
    initial = {k: inventory(work, k) for k in ("Pair", "Other/Pair")}
    changes = ops(dict(type="RenameImage", image="Glove", newName="Both"),
                  dict(type="RenamePalette", palette="BW", newName="New"))

    def stop(step):
        if phase == step:
            raise OSError("stop")

    def interrupted(*args, **kwargs):
        return save_files(*args, **kwargs, checkpoint=stop)

    monkeypatch.setattr(batch, "save_files", interrupted)
    with pytest.raises(Problem):
        apply(storage, "Pair", changes, {})
    recover(work)
    if phase == "Committed":
        assert "Both" in storage.read("Pair").images
        assert all(storage.read(k).binding["name"] == "New" for k in initial)
    else:
        assert initial == {k: inventory(work, k) for k in initial}
