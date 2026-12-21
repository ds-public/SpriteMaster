"""PNG 入出力。16 ビットは上位バイト切捨てを避ける。"""

from io import BytesIO
import zlib

import numpy as np
from PIL import Image

from ..core.model import Problem


def decode(raw, limits, material=True):
    try:
        with Image.open(BytesIO(raw), formats=["PNG"]) as image:
            for key, size in zip(("maxImageWidth", "maxImageHeight"), image.size):
                if material and (size < 8 or size % 8 or size > limits.get(key, 2048)):
                    raise Problem("INVALID_SIZE", "制作画像は各辺 8 の倍数で設定上限内のみ対応")
            if image.is_animated or "loop" in image.info:
                raise Problem("UNSUPPORTED_IMAGE", "APNG は使用できません")
            image.verify()
            if raw[24] == 16:
                return decode16(raw, *image.size)
        with Image.open(BytesIO(raw), formats=["PNG"]) as image:
            return np.asarray(image.convert("RGBA"))
    except (IndexError, zlib.error, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise Problem("INVALID_IMAGE", "PNG を読み込めません") from exc


def encode(pixels):
    buffer = BytesIO()
    Image.fromarray(pixels).save(buffer, "PNG", compress_level=6, optimize=False)
    return buffer.getvalue()


def decode16(raw, width, height):
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[raw[25]]
    steps = [(0, 0, 1, 1)] if not raw[28] else [
        (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
        (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]
    chunks, key = [], None
    pos = 8
    while pos < len(raw):
        size = int.from_bytes(raw[pos:pos+4], "big")
        kind, data = raw[pos+4:pos+8], raw[pos+8:pos+8+size]
        if kind == b"IDAT":
            chunks.append(data)
        if kind == b"tRNS":
            key = np.frombuffer(data, ">u2")
        pos += size+12
    stride = channels*2
    stream = zlib.decompressobj()
    buf = stream.decompress(b"".join(chunks), height*(width*stride+7)+1)
    if not stream.eof:
        raise ValueError("PNG")
    out = np.empty((height, width, channels), np.uint16)
    pos = 0
    for x, y, dx, dy in steps:
        view = out[y::dy, x::dx]
        if not view.size:
            continue
        length = stride*view.shape[1]
        prior = bytearray(length)
        for row in view:
            method = buf[pos]
            line = bytearray(buf[pos+1:pos+1+length])
            pos += length+1
            if method > 4:
                raise ValueError("PNG filter")
            if method:
                for i, value in enumerate(line):
                    a = line[i-stride] if i >= stride else 0
                    b = prior[i]
                    c = prior[i-stride] if i >= stride else 0
                    p = a+b-c
                    predict = min((a, b, c), key=lambda k: abs(p-k))
                    line[i] = (value+(0, a, b, (a+b)//2, predict)[method]) & 255
            row[:] = np.frombuffer(line, ">u2").reshape(-1, channels)
            prior = line
    if pos != len(buf):
        raise ValueError("PNG length")
    result = np.full((height, width, 4), 255, np.uint8)
    values = (out.astype(np.uint32)+128)//257
    result[..., :3] = values[..., :1 if channels < 3 else 3]
    if channels in (2, 4):
        result[..., 3] = values[..., -1]
    elif key is not None:
        result[..., 3][(out == key).all(axis=2)] = 0
    result.flags.writeable = False
    return result
