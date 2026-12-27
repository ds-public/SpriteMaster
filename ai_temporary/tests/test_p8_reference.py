"""P8i 再生ライブラリ向けの期待値と、本体の計算結果を照合する。"""

import json
from pathlib import Path
from runpy import run_path

import pytest

from sprite_master.adapters.storage import Storage
from sprite_master.application.preview import simulate

TESTS = Path(__file__).parent
FOLDER = TESTS/"Reference/Particles"
REFERENCE = run_path(str(FOLDER/"reference.py"))
DATA = json.loads((FOLDER/"Expected.json").read_text("utf-8"))
NEAR = dict(DATA["tolerance"], age=1e-9, lifetime=1e-9, animationFrame=1e-6)


def compare(actual, expected):
    assert len(actual) == len(expected)
    for a, b in zip(actual, expected):
        assert a.keys() == b.keys()
        for key, value in b.items():
            if value is not None and key in NEAR:
                assert a[key] == pytest.approx(value, abs=NEAR[key], rel=0), (b["emitterId"], b["index"], key)
            else:
                assert a[key] == value, (b["emitterId"], b["index"], key)


def run(doc, name, seed, loop, time):
    options = dict(behavior=name, seed=seed, time=time)
    if loop is not None:
        options["loop"] = loop
    return simulate(doc, options)["particles"]


def test_expected_is_current():
    """保存した期待値が、仕様書の式だけで書いた独立計算と一致する。"""
    assert REFERENCE["tidy"](REFERENCE["expected"]()) == DATA
    assert min(len(c["particles"]) for c in DATA["cases"]) > 0


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: f"{c['behavior']}-{c['time']}-{c.get('loop')}")
def test_simulate_matches_expected(case):
    compare(run(Storage(FOLDER).read("Check"), case["behavior"], case["seed"], case.get("loop"), case["time"]),
            case["particles"])


@pytest.mark.parametrize("name", ["Campfire", "Sparks"])
def test_samples_match_reference(name):
    folder = TESTS.parents[1]/"Samples/Standard/Effects"/name
    definition, anims = REFERENCE["load"](folder)
    doc = Storage(folder.parents[1]).read("Effects/"+name)
    for behavior in definition["behaviors"]:
        for time in (0, .37, 1.7):
            compare(run(doc, behavior["id"], 5, None, time),
                    REFERENCE["simulate"](definition, anims, behavior["id"], 5, None, time))
