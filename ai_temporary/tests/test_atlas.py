"""X08 アトラスの出力寸法と、配置の決定性・収容範囲。"""

import random

import numpy as np
import pytest

from sprite_master.core.atlas import pack, place, short_side, unpack
from sprite_master.core.model import Problem

MODES = "MultipleOf8", "PowerOfTwo"


def images(sizes):
    return {f"I{i:04}": np.full((h, w, 4), (i % 251, i // 251, 7, 0 if i % 5 == 0 else 255), np.uint8)
            for i, (w, h) in enumerate(sizes)}


def run(sources, mode="MultipleOf8", limit=2048):
    return pack("Test", sources, {"limits": {"maxAtlasDimension": limit}}, mode, [])


@pytest.mark.parametrize("size,count,mode,expected", [
    (8, 1000, "MultipleOf8", (360, 280)), (8, 1000, "PowerOfTwo", (256, 512)),
    (16, 500, "MultipleOf8", (360, 456)), (16, 500, "PowerOfTwo", (512, 512)),
    (8, 1, "MultipleOf8", (8, 8)), (8, 4, "MultipleOf8", (24, 24)),
])
def test_uniform(size, count, mode, expected):
    pixels, table = run(images([(size, size)]*count), mode)
    assert (pixels.shape[1], pixels.shape[0]) == expected
    assert len(table["rects"]) == count


@pytest.mark.parametrize("mode", MODES)
def test_mixed(mode):
    """以前の配置（上限四方へ短辺優先）より大きくならず、収まる入力を落とさない。往復と決定性も確かめる。"""
    rng = random.Random(20261220)
    for limit in (100, 128, 250, 512, 2048):
        side = 1 << limit.bit_length()-1 if mode == "PowerOfTwo" else limit//8*8
        for _ in range(12):
            choices = rng.choice([[8], [8, 16], [8, 16, 24, 64], [16, 48, 80]])
            sources = images([(rng.choice(choices), rng.choice(choices)) for _ in range(rng.randint(2, 50))])
            sizes = sorted(((k, v.shape[1]+2, v.shape[0]+2) for k, v in sources.items()),
                           key=lambda s: (-s[1]*s[2], -max(s[1:]), -s[1], s[0]))
            before = place(sizes, side, side, short_side)
            try:
                pixels, table = run(sources, mode, limit)
            except Problem:
                assert isinstance(before, str) or sum(w*h for _, w, h in sizes) > side*side
                continue
            height, width = pixels.shape[:2]
            assert max(width, height) <= side and not any(
                n & n-1 if mode == "PowerOfTwo" else n % 8 for n in (width, height))
            if not isinstance(before, str):
                old = [1 << (n-1).bit_length() if mode == "PowerOfTwo" else (n+7)//8*8 for n in before[1:]]
                assert width*height <= old[0]*old[1]
            assert [r["image"] for r in table["rects"]] == [s[0] for s in sizes]
            for name, data in unpack(pixels, table).items():
                np.testing.assert_array_equal(data, sources[name])
            shuffled = list(sources.items())
            rng.shuffle(shuffled)
            again, rects = run(dict(shuffled), mode, limit)
            assert rects == table and np.array_equal(again, pixels)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("size", [(1920, 1080), (2048, 2048)])
def test_single_atlas(mode, size):
    width, height = size
    sources = images([size])
    name, original = next(iter(sources.items()))
    original[0, 0] = (12, 34, 56, 0)
    original[-1, -1] = (255, 32, 16, 255)
    pixels, table = run(sources, mode)
    assert table["rects"] == [dict(image=name, x=0, y=0, width=width, height=height)]
    np.testing.assert_array_equal(pixels, original)
    np.testing.assert_array_equal(unpack(pixels, table)[name], original)
    with pytest.raises(Problem):
        unpack(pixels[:-8], table)
    with pytest.raises(Problem):
        run(sources, mode, width-8)
    with pytest.raises(Problem):
        run(images([(2048, 2048), (8, 8)]), mode)


def test_fill_rate():
    rng = random.Random(1)
    sizes = [(rng.choice([8, 16, 32, 48, 96]), rng.choice([8, 16, 32, 48, 96])) for _ in range(300)]
    pixels, _ = run(images(sizes))
    assert sum((w+2)*(h+2) for w, h in sizes)/(pixels.shape[0]*pixels.shape[1]) > .95


def test_narrow():
    """細長くなるのは、画像自体が細長い場合だけにする。"""
    assert run(images([(1000, 8)]))[0].shape[:2] == (8, 1000)
    height, width = run(images([(8, 8)]*1000))[0].shape[:2]
    assert max(width, height) <= 2*min(width, height)
