"""出力先の保護、計画変更、強制終了と再起動。"""

from dataclasses import replace
import subprocess
import sys

import pytest

from sprite_master.adapters import delivery
from sprite_master.adapters.storage import Storage
from sprite_master.application.exporting import export
from sprite_master.application.verification import times, verify
from sprite_master.core.model import Problem
from test_p2 import work


def test_batch(work):
    store = Storage(work)
    opts = dict(format="elements", batch=True, output=str(work/"Build"))
    with pytest.raises(Problem):
        export(store, ".", dict(opts, flat=True), [], [])
    plan = export(store, ".", {**opts, "dry-run": True}, [], [])
    with pytest.raises(Problem) as e:
        export(store, ".", {**opts, "expect-revision": "0"*64}, [], [])
    assert e.value.status == 6 and not (work/"Build").exists()
    with delivery.locked([work/"Build/Tree"]):
        with pytest.raises(Problem) as e:
            export(store, ".", opts, [], [])
        assert e.value.status == 5
    assert export(store, ".", opts, [], [])["targets"] == plan["targets"]
    assert len(export(store, ".", opts, [], [])["targets"]) == 4
    for key in ("Other/Pair", "Pair"):
        assert (work/"Build"/key/"Pair.json").exists()


def test_selection(work):
    folder = work/"Mini/Animations"
    folder.mkdir(exist_ok=True)
    (folder/"Debug.json").write_bytes(b"{")
    opts = dict(format="atlas", output=str(work/"Build/Mini"))
    with pytest.raises(Problem):
        export(Storage(work), "Mini", opts, [], [])
    export(Storage(work), "Mini", {**opts, "no-animations": True}, [], [])
    assert not (work/"Build/Mini/Animations").exists()


def test_count(work):
    anim = dict(tracks=[dict(rotation=[dict(frame=0), dict(frame=5)])])
    assert [2*(1+len(times(anim, m))) for m in ("standard", "detailed", "all-frames")] == [6, 8, 16]
    assert 2.5 in times(anim, "all-frames")
    for end in (4997, 4998):
        doc = replace(Storage(work).read("Mini"), animations={"A": dict(durationFrames=end, tracks=[])})
        report, infos = {}, []

        def stop(phase, value):
            raise StopIteration(phase)

        with pytest.raises(StopIteration):
            verify([(doc, doc)], "all-frames", report, stop, infos)
        assert report["verificationPlan"]["plannedComparisons"] == (end+2)*2
        assert bool(infos) == (end == 4998)


WORKER = """
from pathlib import Path
import sys, os
from sprite_master.adapters.storage import Storage
from sprite_master.application.exporting import export
root = Path(sys.argv[1])
def stop(phase, value):
    if phase == sys.argv[2]:
        os._exit(71)
export(Storage(root), "Mini", dict(format=sys.argv[3], output=str(root/sys.argv[4])), [], [], stop)
"""


@pytest.mark.parametrize("phase", ["Prepared", "Applying", "Applied", "Committed"])
@pytest.mark.parametrize("fmt,path", [("atlas", "Build/Mini"), ("sheet", "Sheet.png")])
def test_restart(work, phase, fmt, path):
    result = subprocess.run([sys.executable, "-c", WORKER, str(work), phase, fmt, path], timeout=30)
    assert result.returncode == 71
    with Storage(work).access(write=True):
        pass
    dest = work/path
    files = list(dest.glob("*.*")) if fmt == "atlas" else list(work.glob("Sheet.*"))
    assert len(files) == ((3 if fmt == "atlas" else 2) if phase == "Committed" else 0)


def test_cancel(work):
    def stop(phase, value):
        if phase == "Ready":
            raise Problem("EXPORT_CANCELLED", phase, 130)

    with pytest.raises(Problem) as e:
        export(Storage(work), "Mini", dict(format="atlas", output=str(work/"Build/Mini")), [], [], stop)
    assert e.value.status == 130 and not (work/"Build").exists()


def test_recovery_conflict(work):
    result = subprocess.run([sys.executable, "-c", WORKER, str(work), "Applied", "atlas", "Build/Mini"], timeout=30)
    assert result.returncode == 71
    first = next((work/"Build/Mini").iterdir())
    raw = first.read_bytes()
    first.write_bytes(b"external")
    with pytest.raises(Problem) as exc:
        delivery.recover_outputs(work, False)
    assert exc.value.status == 6 and first.read_bytes() == b"external"
    first.write_bytes(raw)
    with pytest.raises(InterruptedError):
        delivery.recover_outputs(work, False, lambda phase: (_ for _ in ()).throw(InterruptedError()))
    delivery.recover_outputs(work, False)
    assert not first.exists()


def test_apply_conflict(work):
    dest = work/"Build/Mini"
    path = dest/"Mini.json"

    def change(phase, item):
        if phase == "Prepared":
            dest.mkdir(parents=True)
            path.write_bytes(b"external")

    with pytest.raises(Problem) as exc:
        export(Storage(work), "Mini", dict(format="atlas", output=str(dest)), [], [], change)
    assert exc.value.status == 6 and path.read_bytes() == b"external"
    assert list(dest.iterdir()) == [path]


def test_bone_only(work):
    import json
    main = work/"Mini/Mini.json"
    doc = json.loads(main.read_bytes())
    doc["elements"][0]["image"] = None
    main.write_text(json.dumps(doc), encoding="utf8")
    output = work/"Build/Mini"
    store = Storage(work)
    with pytest.raises(Problem):
        export(store, "Mini", dict(format="atlas", output=str(output)), [], [])
    export(store, "Mini", dict(format="elements", output=str(output)), [], [])
    assert (output/"Elements").is_dir() and not list((output/"Elements").iterdir())


def test_keys_only(work):
    import json
    folder = work/"Mini"
    (folder/"Animations").mkdir(exist_ok=True)
    for name in ("Walk", "Debug"):
        (folder/f"Elements/{name}.png").write_bytes((folder/"Elements/Dot.png").read_bytes())
        row = dict(elementId="Dot", image=[dict(frame=5, value=name)])
        (folder/f"Animations/{name}.json").write_text(json.dumps(dict(type="Animation", formatVersion=2,
                                                                     tracks=[row])), encoding="utf8")
    output = work/"Build/Mini"
    export(Storage(work), "Mini", dict(format="atlas", output=str(output), animations="Walk"), [], [])
    assert {r["image"] for r in json.loads((output/"Mini_Atlas.json").read_bytes())["rects"]} == {"Walk", "Dot"}
    assert (output/"Animations/Walk.json").read_bytes() == (folder/"Animations/Walk.json").read_bytes()


SWITCH = """
import os, sys
from pathlib import Path
from sprite_master.adapters import delivery
from sprite_master.adapters.storage import Storage
from sprite_master.application.exporting import export
root = Path(sys.argv[1])
def stop(phase, value=None):
    if phase == "Restored" or phase == "Applied" and (len(value) == 69 or sys.argv[2] == "before" and value == "Pair_Atlas.png"):
        os._exit(73)
if sys.argv[2] == "resume":
    delivery.recover_outputs(root, False, stop)
else:
    export(Storage(root), ".", dict(format="atlas", batch=True, select=["Pair", "Mini"],
           output=str(root/"Build"), confirm=True), [], [], stop)
"""


@pytest.mark.parametrize("phase", ["before", "after"])
def test_batch_restart(work, phase):
    store = Storage(work)
    export(store, ".", dict(format="elements", batch=True, select=["Pair", "Mini"],
                            output=str(work/"Build")), [], [])

    def capture():
        return {p: p.read_bytes() for folder in [work/"Build", work/".SpriteMaster/Exports"]
                for p in folder.rglob("*") if p.is_file()}

    def interrupt(edge):
        result = subprocess.run([sys.executable, "-c", SWITCH, str(work), edge], timeout=30)
        assert result.returncode == 73

    original = capture()
    interrupt(phase)
    current = capture()
    assert current != original
    with pytest.raises(Problem):
        with store.access():
            pass
    assert capture() == current
    backup = next(p for p in (work/delivery.JOURNALS).glob("*/Original/**/*") if p.is_file())
    raw = backup.read_bytes()
    backup.write_bytes(b"broken")
    with pytest.raises(Problem):
        delivery.recover_outputs(work, False)
    assert capture() == current
    backup.write_bytes(raw)
    interrupt("resume")
    for _ in range(2):
        with store.access(write=True):
            assert capture() == original
