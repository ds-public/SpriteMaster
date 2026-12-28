"""プロジェクトフォルダを境界としてファイルを探索・照合する。"""

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator

from ..core.behaviors import canonical as canonical_particle
from ..core import colors, states
from ..core.checks import inspect
from ..core.time_edit import canonical
from ..core.model import Problem, Snapshot
from ..core.palettes import adjustment, complete, full_title, validate
from .json_io import load_schema, parse_json
from .png_io import decode


KINDS = ("CompositeSprite", "Particle")
# プロジェクトの管理ファイル。LEGACY は 0.8.1 までの名前で、次にプロジェクトを保存するときに置き換える
SUFFIX, LEGACY = ".sm.json", "SpriteMaster.json"
# 管理ファイルに書く、最後に保存した日時。保存のたびに変わるため、設定や照合値には含めない
SAVED = "savedAt"
DRAFT = ".SpriteMaster/ProjectDraft.json"
# アニメーションステート群。制作対象のフォルダの直下に置く
STATES = "Animation.json"
# 制作対象の名前に使えないもの。定義ファイルが、直下に置くほかのファイルと重なる
RESERVED = ("editor", "animation")


def states_path(target):
    """アニメーションステート群のパス。以前に作られた Animation という名前の対象では、定義と重なるため None。"""
    return None if target.split("/")[-1].lower() == "animation" else f"{target}/{STATES}"


def is_project(name):
    """ルート相対のパスが、プロジェクトの管理ファイルか。"""
    return "/" not in name and (name == LEGACY or name.lower().endswith(SUFFIX))


def project_file(root, saving=False):
    """管理ファイルの名前。まだなければ、これから作る名前を返す。

    フォルダと同名のものを優先し、なければ（フォルダを改名やコピーした場合）、1 つだけある *.sm.json を使う。
    saving なら、以前の名前の代わりに新しい名前を返す。
    """
    own = (root.name or "Project")+SUFFIX
    if (root/own).is_file():
        return own
    found = sorted(path.name for path in root.glob("*"+SUFFIX) if path.is_file())
    if len(found) > 1:
        raise Problem("INVALID_ROOT", f"プロジェクトの管理ファイルが複数あります　{'、'.join(found)}", 2)
    if found:
        return found[0]
    return LEGACY if not saving and (root/LEGACY).is_file() else own


def project_files(root):
    """管理ファイルの {名前: 内容}。なければ空。"""
    path = safe(root, project_file(root))
    return {path.name: path.read_bytes()} if path.exists() else {}


def project_of(files):
    """読み取ったファイルに含まれるプロジェクトの設定。"""
    project = next((checked(raw, "Project") for name, raw in files.items() if is_project(name)), {})
    return {key: value for key, value in project.items() if key != SAVED}


def saved_at(root):
    """プロジェクトを最後に保存した日時。記録がなければ、管理ファイルの更新日時を使う。"""
    path = safe(root, project_file(root))
    if not path.exists():
        return None
    text = checked(path.read_bytes(), "Project").get(SAVED)
    found = datetime.fromisoformat(text) if text else datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    return found.astimezone()


def unstamped(raw, stamp=None):
    """管理ファイルの内容から、保存した日時を除くか、stamp に替える。書き方の違いも揃える。"""
    try:
        obj = parse_json(raw)
    except (ValueError, RecursionError):
        return raw
    if not isinstance(obj, dict):
        return raw
    obj.pop(SAVED, None)
    if stamp:
        obj[SAVED] = stamp
    return (json.dumps(obj, ensure_ascii=False, indent="\t")+"\n").encode()


def root_path(value=None):
    value = value or os.getenv("SPRITEMASTER_ROOT")
    here = Path.cwd()
    if value:
        root = Path(value).resolve()
    else:
        root = next((p for p in (here, *here.parents) if (p/LEGACY).is_file() or any(p.glob("*"+SUFFIX))), here)
    if not root.is_dir():
        raise Problem("INVALID_ROOT", "プロジェクトフォルダが見つかりません", 2)
    return root


def safe(root, path):
    current = root
    for part in path.split("/"):
        if (not part or part.endswith((" ", ".")) or re.search(r'[\\:*?"<>|\x00-\x1f]', part)
                or (os.path.isreserved(part) if hasattr(os.path, "isreserved") else Path(part).is_reserved())):
            raise Problem("INVALID_ARGUMENT", f"無効な相対パスです {path}", 2)
        current /= part
        if current.is_symlink() or current.is_junction():
            raise Problem("INVALID_ARGUMENT", f"リンクを使用できません {path}", 2)
    return current


def folder(root, target):
    path = safe(root, target)
    if target.split("/")[0].lower() in (".spritemaster", "palettes"):
        raise Problem("INVALID_ARGUMENT", "管理用のフォルダです", 2)
    if not re.fullmatch("[A-Za-z0-9_-]+", path.name):
        raise Problem("INVALID_NAME", target)
    if not path.is_dir() or path.resolve().relative_to(root).as_posix() != target:
        raise Problem("SPRITE_NOT_FOUND", target)
    return path


def discover(root):
    result = []
    excluded = set()
    for path in safe(root, ".SpriteMaster/Exports").glob("*.json"):
        try:
            obj = checked(safe(path.parent, path.name).read_bytes(), "ExportManifest")
            excluded.add(Path(obj["output"]))
        except Problem:
            continue
    for parent, dirs, files in os.walk(root):
        path = Path(parent)
        dirs[:] = [n for n in dirs if not n.startswith(".") and path/n not in excluded
                   and not (path == root and n.lower() == "palettes")
                   and not (path / n).is_symlink() and not (path / n).is_junction()]
        if path != root and path.name + ".json" in files and re.fullmatch("[A-Za-z0-9_-]+", path.name):
            target = path.relative_to(root).as_posix()
            safe(root, target + "/" + path.name + ".json")
            result.append(dict(path=target, name=path.name))
            dirs.clear()
    return sorted(result, key=lambda item: item["path"])


def kind_of(raw):
    """種類は同名 JSON の type だけで決める。"""
    try:
        obj = parse_json(raw)
    except (ValueError, RecursionError) as exc:
        raise Problem("INVALID_JSON", f"制作対象の JSON を読めません: {exc}") from exc
    kind = obj.get("type") if isinstance(obj, dict) else None
    if kind not in KINDS:
        detail = "" if kind is None else f"（type が {json.dumps(kind, ensure_ascii=False)[:80]}）"
        raise Problem("INVALID_SCHEMA", f"制作対象の種類を判別できません{detail}")
    return kind


def labels(raw):
    """一覧に添える名前と説明。形式の検査はしないため、正しくない値は除く。"""
    obj = parse_json(raw)
    return {key: obj[field] for key, field in (("displayName", "name"), ("memo", "memo"))
            if isinstance(obj.get(field), str) and obj[field]}


def definition(raw):
    kind = kind_of(raw)
    data = checked(raw, kind)
    return canonical_particle(data) if kind == "Particle" else data


@lru_cache
def validator(name):
    return Draft202012Validator(load_schema(name))


def nearest(error):
    """候補が複数ある形式では、type が一致する候補の内側にある原因を示す。"""
    while error.context:
        kind = error.instance.get("type") if isinstance(error.instance, dict) else None
        groups = {}
        for child in error.context:
            groups.setdefault(child.schema_path[0], []).append(child)
        # type の値が違う候補と、null などの別の型の候補は原因から外す。
        near = [g for g in groups.values() if not any(
            list(c.relative_path) == ["type"] or not c.relative_path and c.validator == "type" for c in g)]
        if len(near) != 1 or (error.validator == "oneOf" and kind is None):
            break
        error = near[0][0]
    return error


def checked(raw, name):
    try:
        obj = parse_json(raw)
    except (ValueError, RecursionError) as exc:
        raise Problem("INVALID_JSON", f"{name}: {exc}") from exc
    if name == "Operations" and isinstance(obj, dict) and obj.get("formatVersion") == 1:
        raise Problem("UNSUPPORTED_FORMAT_VERSION", "操作 JSON の formatVersion 1 は旧表記 #RRGGBBAA のため実行できません。"
                      f"色を #AARRGGBB に直し、formatVersion を {colors.VERSION} にしてください")
    if colors.outdated(obj, name):
        obj = colors.migrate(obj)
    error = next(validator(name).iter_errors(obj), None)
    if error:
        error = nearest(error)
        raise Problem("INVALID_SCHEMA", f"{name} {error.json_path}: {error.message[:180]}")
    if name == "Palette":
        return complete(obj, grow=True)
    return colors.rewrite(obj, colors.canonical) if name in (*colors.KINDS, "Operations") else obj


def upgraded(raw, name):
    """ファイルをそのまま渡す前に、旧版と省略表記だけを現在の正式表記へ直す。"""
    obj = checked(raw, name)
    if obj == parse_json(raw):
        return raw
    return (json.dumps(obj, ensure_ascii=False, indent="\t", allow_nan=False)+"\n").encode()


def outdated(files):
    """旧版のまま保存されている制作ファイルのパス。読めないファイルは通常の検査に任せる。"""
    result = []
    for path, raw in files.items():
        if not path.endswith(".json"):
            continue
        try:
            obj = parse_json(raw)
        except (ValueError, RecursionError):
            continue
        if isinstance(obj, dict) and colors.outdated(obj, obj.get("type")):
            result.append(path)
    return sorted(result)


def digest(*fields):
    sha = hashlib.sha256()
    for field in fields:
        value = field.encode() if isinstance(field, str) else field
        sha.update(len(value).to_bytes(8, "big"))
        sha.update(value)
    return "sha256:" + sha.hexdigest()


def inventory(root, target, selected=None):
    path = folder(root, target)
    main = safe(path, path.name + ".json")
    if not main.is_file():
        raise Problem("SPRITE_NOT_FOUND", str(main))
    paths = [main]
    for optional in (safe(path, "Editor.json"), *([safe(root, states_path(target))] if states_path(target) else []),
                     safe(root, project_file(root))):
        if optional.exists():
            paths.append(optional)
    for sub, suffix in (("Elements", ".png"), ("Animations", ".json")):
        directory = safe(path, sub)
        if directory.exists():
            paths.extend(safe(directory, f.name) for f in directory.iterdir()
                         if f.suffix.lower() == suffix and (selected is None or sub != "Animations" or f.stem in selected))
    files = {p.relative_to(root).as_posix(): p.read_bytes() for p in paths}
    if target+"/Editor.json" in files:
        try:
            name = checked(files[target+"/Editor.json"], "Editor").get("palette", {}).get("name")
        except Problem:
            name = None
        if name:
            key = f"Palettes/{name}.json"
            palette = safe(root, key)
            if palette.exists():
                files[key] = palette.read_bytes()
    return files


def catalog(root):
    directory = safe(root, "Palettes")
    if not directory.exists():
        return {}
    return {f"Palettes/{p.name}": safe(directory, p.name).read_bytes()
            for p in sorted(directory.iterdir()) if p.suffix.lower() == ".json"}


def palettes(files):
    return validate({Path(n).stem: checked(raw, "Palette") for n, raw in files.items()
                     if n.startswith("Palettes/")})


def palette_notes(files):
    """以前の定義を今の規則に合わせたときに、上限や色が変わったパレットの説明。"""
    notes = []
    for path, raw in files.items():
        if path.startswith("Palettes/"):
            palette, source = checked(raw, "Palette"), parse_json(raw)
            if colors.outdated(source, "Palette"):
                source = colors.migrate(source)
            text = adjustment(source, palette)
            if text:
                notes.append(f"{full_title(Path(path).stem, palette)}　{text}")
    return notes


def revision(files):
    return digest(*(part for key in sorted(files) for part in (key, unstamped(files[key]) if is_project(key) else files[key])))


def read_sprite(root, target, schema_only=False, *, allow_broken_editor=False):
    files = inventory(root, target)
    if "atlas_image" in definition(next(iter(files.values()))):
        from .atlas_io import load
        doc, _ = load(root/target/(Path(target).name+".json"), root, [])
        return len(doc.animations)+2 if schema_only else doc
    return from_files(files, target, schema_only, allow_broken_editor)


def groups_of(files, target):
    path = states_path(target)
    return states.canonical(checked(files[path], "AnimationStates")) if path in files else []


def from_files(files, target, schema_only=False, allow_broken_editor=False):
    data = definition(files[target+"/"+Path(target).name+".json"])
    project = project_of(files)
    key = target + "/Editor.json"
    lock = None
    try:
        editor = checked(files[key], "Editor") if key in files else {}
    except Problem:
        if not allow_broken_editor:
            raise
        editor = {}
        lock = "INVALID_EDITOR"
    animations = [n for n in files if n.startswith(target + "/Animations/")]
    if schema_only:
        for name in animations:
            checked(files[name], "Animation")
        groups_of(files, target)
        return sum(n.endswith(".json") for n in files)
    from ..core.atlas import limits as atlas_limits
    atlas_limits(project)
    if "atlas_image" in data:
        raise Problem("UNSUPPORTED_FEATURE", "アトラスは閲覧専用で開いてください")
    motions = {}
    for path in animations:
        if not path.endswith(".json"):
            raise Problem("INVALID_NAME", path)
        motions[Path(path).stem] = canonical(checked(files[path], "Animation"))
    palette = editor.get("palette", {})
    available = palettes(files)
    if palette.get("name") and palette["name"] not in available:
        lock = "PALETTE_NOT_FOUND"
    images = {}
    limits = project.get("limits", {})
    for name, raw in files.items():
        if name.startswith(target + "/Elements/"):
            image = Path(name).stem
            if not re.fullmatch("[A-Za-z0-9_-]+", image) or not name.endswith(".png"):
                raise Problem("INVALID_NAME", name)
            images[image] = decode(raw, limits)
    doc = Snapshot(target, data, images, editor, project, revision(files),
                    motions, lock, available, groups=groups_of(files, target)).check()
    inspect(doc)
    return doc
