"""JSON の字句検査と配布物に含まれる Schema の読み込み。"""

import json
import math
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schema"
SCHEMA_NAMES = (
    "Animation", "AnimationStates", "CommandResult", "CompositeSprite", "Editor", "ExportManifest",
    "ExportTransaction", "Generation", "ImageTransaction", "LastExport", "MoveTransaction", "Operations", "Palette",
    "Particle", "Project",
    "RenderReference", "SpriteAtlas", "SpriteSheet", "Transaction",
)


def _unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"キーが重複しています {key!r}")
        result[key] = value
    return result


def _finite_number(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(f"有限数が必要です {token}")
    return value


def parse_json(raw: bytes):
    """BOM と暗黙の UTF-16 判定を避け、必ず UTF-8 として読む。"""
    return json.loads(
        raw.decode("utf-8"), object_pairs_hook=_unique_object,
        parse_float=_finite_number, parse_constant=_finite_number,
    )


def load_schema(name: str) -> dict:
    if name not in SCHEMA_NAMES:
        raise ValueError("未登録の Schema です")
    try:
        definition = parse_json((SCHEMA_DIR / f"{name}.schema.json").read_bytes())
        if not isinstance(definition, dict):
            raise ValueError("定義はオブジェクトで指定してください")
        Draft202012Validator.check_schema(definition)
    except (ValueError, SchemaError, RecursionError) as exc:
        raise OSError(f"{name} の同梱定義が壊れています") from exc
    return definition
