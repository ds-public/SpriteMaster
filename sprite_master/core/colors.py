"""色の文字列表記。#AARRGGBB と #RRGGBB を読み、#AARRGGBB（大文字 8 桁）で書く。

画素配列と計算は RGBA 順で、文字列の並びを知るのはこのモジュールだけにする。
"""

import re

import numpy as np

from .model import Problem

NOTATION = "色は #AARRGGBB か #RRGGBB で指定してください"
PATTERN = "#(?:[0-9A-Fa-f]{2})?[0-9A-Fa-f]{6}"
# 色を含む保存形式。formatVersion 1 は #RRGGBBAA、2 から #AARRGGBB。
KINDS = ("CompositeSprite", "Particle", "Animation", "Palette", "RenderReference")
VERSION = 2


def valid(text):
    return bool(re.fullmatch(PATTERN, text))


def canonical(text):
    """6 桁には A=FF を補い、大文字 8 桁へ揃える。"""
    if not valid(text):
        raise Problem("INVALID_COLOR", f"{text}　{NOTATION}")
    digits = text[1:].upper()
    return "#"+digits.rjust(8, "F")


def rgba(text):
    """RGBA 順の uint8 配列。"""
    value = np.frombuffer(bytes.fromhex(canonical(text)[1:]), dtype=np.uint8)
    return value[[1, 2, 3, 0]]


def hex_color(pixel):
    """RGBA 順の 4 成分（0～255 の整数）から正式表記を作る。"""
    r, g, b, a = (int(n) for n in pixel)
    return f"#{a:02X}{r:02X}{g:02X}{b:02X}"


def opaque(text):
    """画面の色見本用に、A を除いた #RRGGBB。"""
    return "#"+canonical(text)[3:]


def transparent(text):
    return canonical(text).startswith("#00")


def reorder(text):
    """formatVersion 1 の #RRGGBBAA を並べ替える。当時は 8 桁だけを許可していた。"""
    if not re.fullmatch("#[0-9A-Fa-f]{8}", text):
        raise Problem("INVALID_COLOR", f"{text}　formatVersion 1 の色は #RRGGBBAA です")
    return ("#"+text[7:]+text[1:7]).upper()


def _apply(value, convert):
    """単一の色、幅 {min, max}、キー配列の value を変換する。不正な値は Schema の検査に残す。"""
    if isinstance(value, str):
        return convert(value) if valid(value) else value
    if isinstance(value, dict):
        return {k: _apply(v, convert) if k in ("min", "max", "value") else v for k, v in value.items()}
    if isinstance(value, list):
        return [_apply(v, convert) for v in value]
    return value


def rewrite(data, convert):
    """保存形式と操作に含まれる色の項目だけを変換した複製を返す。名前やイベント値は変えない。"""
    if isinstance(data, list):
        return [rewrite(v, convert) for v in data]
    if not isinstance(data, dict):
        return data
    result = {}
    for key, value in data.items():
        if key in ("color", "colorOverLife", "blendColor", "startColor", "endColor") or (
                key == "background" and isinstance(value, str)):
            result[key] = _apply(value, convert)
        elif key in ("key", "keys") and data.get("property") == "color":
            result[key] = _apply(value, convert)
        else:
            result[key] = rewrite(value, convert)
    return result


def outdated(data, name):
    """旧表記で保存された形式か。真偽値の true は版番号とみなさない。"""
    version = data.get("formatVersion") if isinstance(data, dict) else None
    return name in KINDS and not isinstance(version, bool) and version == 1


def migrate(data):
    """formatVersion 1 の内容を、値を変えずに現在の表記へ直した複製を返す。"""
    return rewrite(data, reorder) | dict(formatVersion=VERSION)
