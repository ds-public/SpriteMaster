"""一括操作で依存する正式データと外部入力を固定する。"""

from dataclasses import replace
from pathlib import Path
import os

from ..core.model import Problem, Snapshot
from ..core.palettes import COMMON, rename_ref
from . import workspace as ws, relocation, generations
from ..core import states
from ..core.structure import normalized
from .png_io import decode
from .transactions import save_files


def conflict():
    return Problem("EXTERNAL_MODIFICATION", "依存するファイルが変更されました", 6)


def external(kind, raw):
    return ws.checked(raw, "Palette") if kind == "ImportPalette" else decode(raw, {}, False)


def refs(root):
    result = {}
    def fail(error):
        raise error

    for parent, directories, files in os.walk(root, onerror=fail):
        directory = Path(parent)
        if directory == root:
            directories[:] = [k for k in directories if k.lower() not in (".spritemaster", "palettes")]
        for child in directories:
            ws.safe(root, (directory/child).relative_to(root).as_posix())
        if "Editor.json" in files:
            key = (directory/"Editor.json").relative_to(root).as_posix()
            result[key] = ws.safe(root, key).read_bytes()
    return result


class Batch:
    def __init__(self, storage, target, ops, options, raw):
        self.storage, self.target, self.ops = storage, target, ops
        self.root = storage.root
        self.common = any(op["type"] in COMMON + ["ExtractPalette"] for op in ops)
        if target == "." and any(op["type"] not in COMMON + ["SetProject"] for op in ops):
            raise Problem("INVALID_ARGUMENT", "ルートでは共通パレット操作と SetProject が使えます", 2)
        self.cross = any(op["type"] in ("DeletePalette", "RenamePalette") for op in ops)
        self.sources = {op["sourceSprite"] for op in ops if "sourceSprite" in op and op["sourceSprite"] != target}
        self.names = {op["palette"] for op in ops if "palette" in op and isinstance(op["palette"], str)}
        self.moving = any(op["type"] == "RenameSprite" for op in ops)
        self.reset = any(op["type"] == "ResetEditor" for op in ops)
        self.expected = options.get('expect-revision')
        self.move = None
        self.copies = {}
        self.inputs = {}
        fields = ["apply", target, options.get("image", ""), raw]
        if options.get("single"):
            fields = [options.get("command", "import"), target]
            for k, v in sorted(options["single"].items()):
                fields.extend([k, v])
        for i, op in enumerate(ops):
            if op["type"] in ("ImportPalette", "ImportImage"):
                try:
                    path = op["source"]
                    if path not in self.inputs:
                        self.inputs[path] = Path(path).read_bytes()
                    fields.append(self.inputs[path])
                except OSError as exc:
                    if options.get("expect-operation-hash"):
                        raise conflict() from exc
                    raise Problem("READ_FAILED", str(exc), 4) from exc
        self.hash = ws.digest(*fields)
        if options.get("expect-operation-hash", self.hash) != self.hash:
            raise conflict()
        try:
            self.files = self.scan()
        except (OSError, Problem) as exc:
            if options.get("expect-revision"):
                raise conflict() from exc
            raise
        self.revision = ws.revision(self.files)
        if options.get("expect-revision", self.revision) != self.revision:
            raise conflict()
        self.ctx = dict(imports={}, sources={k: storage.read(k) for k in self.sources}, warnings=[])
        for i, op in enumerate(ops):
            if op["type"] in ("ImportPalette", "ImportImage"):
                key = op["source"]
                try:
                    self.ctx["imports"][key] = external(op["type"], self.inputs[key])
                except Problem as exc:
                    exc.index = i
                    raise
        if target == ".":
            project = ws.project_of(self.files)
            doc = Snapshot(".", {"elements": []}, {}, {}, project, self.revision)
        else:
            doc = storage.read(target, allow_broken_editor=self.reset)
            if doc.readonly == "INVALID_EDITOR":
                if len(ops) != 1:
                    raise Problem("INVALID_ARGUMENT", "破損時は ResetEditor を単独指定してください", 2)
                doc = replace(doc, readonly=None)
        self.ctx["relocate"] = lambda doc, op: relocation.relocate(self, doc, op)
        self.base = replace(doc, palettes=ws.palettes(self.files))
        self.verify()

    def scan(self):
        files = relocation.metadata(self.root, self.target) if self.moving else {}
        if self.target != ".":
            files.update(ws.inventory(self.root, self.target))
        else:
            files.update(ws.project_files(self.root))
        for key in self.sources:
            files.update(ws.inventory(self.root, key))
        if self.cross:
            files.update(refs(self.root))
        if self.common:
            files.update(ws.catalog(self.root))
        else:
            for name in self.names:
                key = f"Palettes/{name}.json"
                p = ws.safe(self.root, key)
                if p.exists():
                    files[key] = p.read_bytes()
        return files

    def verify(self):
        try:
            if self.files != self.scan() or any(Path(p).read_bytes() != raw for p, raw in self.inputs.items()):
                raise conflict()
        except (OSError, Problem) as exc:
            raise conflict() from exc

    def plan(self, session):
        doc, base = session.doc, self.base
        changes, count = self.storage.plan(session) if self.target != "." else ({}, 0)
        serialize = self.storage.serialize
        if doc.project != base.project:
            if ws.LEGACY in self.files:
                changes[ws.LEGACY] = None
            changes[ws.project_file(self.root, saving=True)] = serialize(doc.project, "Project")
        for name in sorted(doc.palettes.keys() | base.palettes.keys()):
            prior, current = base.palettes.get(name), doc.palettes.get(name)
            if prior != current:
                key = f"Palettes/{name}.json"
                ws.safe(self.root, key)
                changes[key] = serialize(current, "Palette") if current else None
        if self.cross:
            for path, raw in self.files.items():
                if not path.endswith("/Editor.json") or path == self.target+"/Editor.json":
                    continue
                saved = editor = ws.checked(raw, "Editor")
                for old, new in self.ctx.get("renames", []):
                    editor = rename_ref(editor, old, new)
                if editor.get("palette", {}).get("name") in self.ctx.get("deleted", ()):
                    raise Problem("PALETTE_IN_USE", path)
                if editor != saved:
                    changes[path] = serialize(editor, "Editor")
        for path, palette in self.ctx.get("exports", []):
            dest = Path(path).resolve()
            if (not dest.is_relative_to(self.root) or dest.suffix.lower() != ".json"
                    or dest.exists() or dest.name.lower() in ("editor.json", "animation.json", "spritemaster.json")
                    or dest.name.lower().endswith(ws.SUFFIX)
                    or dest.stem.lower() == dest.parent.name.lower()):
                raise Problem("INVALID_ARGUMENT", "プロジェクトフォルダ内に新規の JSON 出力先を指定してください", 2)
            key = dest.relative_to(self.root).as_posix()
            if key in changes or any(n.lower() in ("palettes", ".spritemaster", "animations", "elements") for n in Path(key).parts):
                raise Problem("INVALID_ARGUMENT", key, 2)
            ws.safe(self.root, key)
            changes[key] = serialize(palette, "Palette")
        if self.reset:
            editor = self.target+"/Editor.json"
            if editor in self.files and not doc.editor:
                changes[editor] = None
        if self.ctx.get("normalize"):
            key = self.target+"/"+Path(self.target).name+".json"
            changes[key] = serialize(normalized(doc), doc.definition["type"])
            for name, anim in doc.animations.items():
                changes[f"{self.target}/Animations/{name}.json"] = serialize(anim, "Animation")
            if doc.groups:
                changes[ws.states_path(self.target)] = serialize(states.document(doc.groups), "AnimationStates")
            if doc.editor:
                changes[self.target+"/Editor.json"] = serialize(dict(type="Editor", formatVersion=1) | doc.editor, "Editor")
            changes = {k: v for k, v in changes.items() if v != self.files.get(k)}
        relocation.plan(self, session, changes)
        self.outputs = set(changes)-set(self.files)
        self.verify()
        return changes, count

    def save(self, changes, backup):
        def guard():
            self.verify()
            for dest in list(self.copies) + ([self.move[1]] if self.move else []):
                try:
                    relocation.destination(self.root, dest)
                except Problem as exc:
                    raise conflict() from exc
            if any(ws.safe(self.root, path).exists() for path in self.outputs):
                raise conflict()

        guard()
        try:
            if self.move and backup:
                token = generations.capture(self.root, self.target)
                key = "@generation/"+token
                self.files[key] = ws.safe(self.root, generations.BASE+token+"/Generation.json").read_bytes()
                changes.update(relocation.redirect({key: self.files[key]}, *self.move))
            save_files(self.root, changes, guard, backup=(backup or self.reset) and not self.move, move=self.move)
            for dest in list(self.copies) + ([self.move[1]] if self.move else []):
                for folder in ("Elements", "Animations"):
                    ws.safe(self.root, dest+"/"+folder).mkdir(exist_ok=True)
            if self.move:
                relocation.clean(self.root, self.target)
                return ws.revision(ws.inventory(self.root, self.move[1]))
        except OSError as exc:
            raise Problem("WRITE_FAILED", str(exc), 4) from exc
        return ws.revision(self.scan())
