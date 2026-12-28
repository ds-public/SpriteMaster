"""GUI の長期編集権と CLI の短期操作を同じ排他・復旧規則に接続する。"""

from contextlib import contextmanager, nullcontext
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import json
import re
import numpy as np

from ..core import states
from ..core.checks import inspect
from ..core.colors import VERSION
from ..core.model import NAME_LENGTH, Problem, Snapshot, described
from ..core.structure import normalized
from . import work, workspace
from .batch import Batch
from .locking import lock
from .png_io import decode, encode
from .transactions import recover, replace as write_file, save_files
from .workspace import DRAFT



def conflict():
    return Problem("EXTERNAL_MODIFICATION", "保存元または操作内容が変更されています", 6)


class Storage:
    def __init__(self, root=None, fresh=False):
        """fresh は、作ったばかりでまだ保存していないプロジェクト。最初に書き込むまで、排他用のファイルも作らない。"""
        self.root = workspace.root_path(root)
        self.fresh = fresh
        self.suspended = False
        self._edit = self._screen = None

    @contextmanager
    def editor(self):
        """GUI の編集権。AI の作業中に起動した場合は、編集権を持たずに始める。"""
        try:
            if not self.fresh:
                self.suspended = self._join()
                if not self.suspended:
                    self.resume()
            yield self
        finally:
            self._release()
            self._leave()
            self.suspended = False

    def _join(self):
        """GUI の起動を記録し、AI の作業中かを返す。"""
        screen = work.screen(self.root)
        active = screen.__enter__()
        self._screen = screen
        return active

    def _leave(self):
        screen, self._screen = self._screen, None
        if screen:
            screen.__exit__(None, None, None)

    def suspend(self):
        """編集権を手放す。取り戻すまで GUI 側の書き込みを拒否する。"""
        if self.fresh:
            self._join()
            self.fresh = False
        self.suspended = True
        self._release()

    def resume(self):
        """編集権を取り戻し、途中で終わった保存があれば復旧する。AI の書き込み中は SESSION_LOCKED。"""
        if self.fresh:
            self._join()
            self.fresh = False
            try:
                self.resume()
            except BaseException:
                self._leave()
                self.fresh = True
                raise
            return
        held = lock(self.root, editor=True)
        held.__enter__()
        self._edit, before, self.suspended = held, self.suspended, False
        try:
            with self.access(write=True, owned=True):
                pass
        except BaseException:
            self.suspended = before
            self._release()
            raise

    def _release(self):
        held, self._edit = self._edit, None
        if held:
            held.__exit__(None, None, None)

    def touch(self, revive=False):
        return work.touch(self.root, revive)

    @contextmanager
    def access(self, write=False, owned=False):
        if write and owned and self.suspended:
            raise Problem("SESSION_LOCKED", "AI が作業中のため変更できません", 5)
        if self.fresh:
            if write:
                self.resume()
            elif not (self.root/".SpriteMaster").exists():
                yield
                return
        with lock(self.root, editor=True) if write and not owned else nullcontext():
            if write and not owned:
                work.allow(self.root)
            with lock(self.root, write=write):
                from .delivery import recover_outputs
                recover_outputs(self.root, readonly=not write)
                recover(self.root, readonly=not write)
                yield

    def batch(self, *args):
        return Batch(self, *args)

    def palettes(self):
        return workspace.palettes(workspace.catalog(self.root))

    def project(self):
        return workspace.project_of(workspace.project_files(self.root))

    def filed(self):
        """プロジェクトの管理ファイルが、現在の名前で保存されているか。"""
        return (self.root/workspace.project_file(self.root, saving=True)).is_file()

    def palette_path(self, key):
        return workspace.safe(self.root, f"Palettes/{key}.json")

    def palette_notes(self):
        return workspace.palette_notes(workspace.catalog(self.root))

    def palette_users(self, name):
        """保存済みの Editor.json のうち、パレットを参照しているもの。"""
        from .batch import refs
        return [path for path, raw in refs(self.root).items()
                if workspace.checked(raw, "Editor").get("palette", {}).get("name") == name]

    @staticmethod
    def import_palette(path):
        return workspace.checked(Path(path).read_bytes(), "Palette")

    def draft(self):
        """保存前に終わった、プロジェクトの未保存の変更。"""
        path = workspace.safe(self.root, DRAFT)
        return path.read_bytes() if path.exists() else None

    def draft_dates(self):
        """未保存の変更を残した日時と、共通パレットとプロジェクト設定を最後に保存した日時。"""
        paths = [workspace.safe(self.root, workspace.project_file(self.root)), *(self.root/"Palettes").glob("*.json")]
        saved = max((path.stat().st_mtime for path in paths if path.exists()), default=0)
        return [datetime.fromtimestamp(t).astimezone() for t in (workspace.safe(self.root, DRAFT).stat().st_mtime, saved)]

    def keep_draft(self, raw):
        if self.draft() == raw:
            return
        with self.access(write=True, owned=True):
            path = workspace.safe(self.root, DRAFT)
            if raw is None:
                path.unlink()
            else:
                write_file(path, raw)

    def list(self, related=False):
        """種類と、名前（displayName）、説明（memo）を添えた一覧。判別できない対象は type を null とし、理由を付ける。

        related なら、同名の JSON が制作データではないフォルダを除く。壊れて読めない JSON は、
        制作データかもしれないため残す。
        """
        result = []
        for item in workspace.discover(self.root):
            try:
                raw = workspace.safe(self.root, f"{item['path']}/{item['name']}.json").read_bytes()
                result.append(item | dict(type=workspace.kind_of(raw)) | workspace.labels(raw))
            except (OSError, Problem) as exc:
                if related and getattr(exc, "code", None) == "INVALID_SCHEMA":
                    continue
                result.append(item | dict(type=None, reason=str(exc) or "読み込めません"))
        return result

    def outdated(self, target):
        return workspace.outdated(workspace.inventory(self.root, target))

    def inspect(self, target, options):
        notes = [("OUTDATED_FORMAT", f"{path} は formatVersion 1 です。migrate で現在の表記へ変換できます")
                 for path in self.outdated(target)]
        notes += [("PALETTE_ADJUSTED", text) for text in workspace.palette_notes(workspace.inventory(self.root, target))]
        return notes+self._inspect(target, options)

    def _inspect(self, target, options):
        selected = set(options) & {"references", "images", "animations", "palettes"}
        if options.get("schema-only"):
            self.read(target, schema_only=True)
            return []
        if not selected or "references" in selected:
            doc = self.read(target)
            issues = inspect(doc)
            if doc.readonly:
                issues.append((doc.readonly, "読み取り専用です"))
            return issues
        self.read(target, schema_only=True)
        files = workspace.inventory(self.root, target)
        if "images" in selected:
            project = workspace.project_of(files)
            for name, raw in files.items():
                if name.endswith(".png"):
                    decode(raw, project.get("limits", {}))
        if "palettes" in selected:
            workspace.palettes(files)
        if "animations" in selected:
            from ..core.model import Snapshot
            motions = {Path(k).stem: workspace.checked(v, "Animation") for k, v in files.items()
                       if k.startswith(target+"/Animations/")}
            definition = workspace.definition(files[target+"/"+Path(target).name+".json"])
            project = workspace.project_of(files)
            images = {Path(k).stem: None for k in files if k.endswith(".png")}
            doc = Snapshot(target, definition, images, {}, project, "", motions,
                           groups=workspace.groups_of(files, target))
            return inspect(doc)
        return []

    def read(self, target, schema_only=False, *, allow_broken_editor=False):
        return workspace.read_sprite(self.root, target, schema_only,
                                     allow_broken_editor=allow_broken_editor)

    @staticmethod
    def import_image(path):
        raw = Path(path).read_bytes()
        return decode(raw, {}, False), workspace.digest(raw)

    @staticmethod
    def create_hash(target, kind="CompositeSprite", name=None, memo=None):
        return workspace.digest("create", target, *([kind] if kind != "CompositeSprite" else []),
                                *([name or "", memo or ""] if name or memo else []))

    @staticmethod
    def operation(target, image, raw):
        return (workspace.checked(raw, "Operations")["operations"],
                workspace.digest("apply", target, image or "", raw))

    def revision(self, target):
        return workspace.revision(workspace.inventory(self.root, target))

    def check(self, target, expected):
        if expected:
            try:
                actual = self.revision(target)
            except (OSError, Problem) as exc:
                raise conflict() from exc
            if actual != expected:
                raise conflict()

    def blank(self, target, kind="CompositeSprite", name=None, memo=None):
        """空の制作対象。名前を省くと、フォルダ名を名前にする。"""
        from .relocation import destination
        destination(self.root, target)
        files = workspace.project_files(self.root)
        project = workspace.project_of(files)
        defaults = project.get("defaults", {})
        editor = {}
        if defaults.get("palette"):
            if defaults["palette"] not in self.palettes():
                raise Problem("PALETTE_NOT_FOUND", defaults["palette"])
            editor = dict(type="Editor", formatVersion=1, palette=dict(name=defaults["palette"], mode=defaults.get("paletteMode", "None")))
        extra = dict(behaviors=[]) if kind == "Particle" else dict(blendMode="Alpha", useGroupOpacity=False)
        definition = described(dict(type=kind, formatVersion=VERSION, elements=[]) | extra,
                               name or target.split("/")[-1][:NAME_LENGTH], memo)
        return Snapshot(target, definition, {},
                        editor, project, workspace.revision(files))

    def create(self, doc):
        path = workspace.safe(self.root, doc.target)
        path.mkdir(parents=True, exist_ok=False)
        try:
            for child in ("Elements", "Animations"):
                (path / child).mkdir()
            name = doc.target + "/" + path.name + ".json"
            raw = self.serialize(doc.definition, doc.definition["type"])

            def verify():
                if {p.name for p in path.iterdir()} != {"Elements", "Animations"}:
                    raise conflict()
                if workspace.revision(workspace.project_files(self.root)) != doc.revision:
                    raise conflict()

            changes = {name: raw}
            if doc.editor:
                changes[doc.target+"/Editor.json"] = self.serialize(doc.editor, "Editor")
            save_files(self.root, changes, verify, backup=False)
        except Exception:
            for child in (path / "Elements", path / "Animations", path):
                if child.is_dir() and not any(child.iterdir()):
                    child.rmdir()
            raise
        return self.read(doc.target)

    @staticmethod
    def serialize(obj, name):
        raw = (json.dumps(obj, ensure_ascii=False, indent="\t", allow_nan=False) + "\n").encode()
        workspace.checked(raw, name)
        return raw

    def plan(self, session):
        base, doc = session.base, session.doc
        changes = {}
        target = base.target
        if normalized(base) != normalized(doc):
            changes[f"{target}/{Path(target).name}.json"] = self.serialize(normalized(doc), doc.definition["type"])
        if base.editor != doc.editor:
            editor = dict(type="Editor", formatVersion=1) | doc.editor
            changes[target + "/Editor.json"] = self.serialize(editor, "Editor") if doc.editor else None
        if base.groups != doc.groups:
            path = workspace.states_path(target)
            if path is None:
                raise Problem("INVALID_NAME", f"{target} は定義ファイルと重なるため、ステート群を保存できません。対象を改名してください")
            changes[path] = self.serialize(states.document(doc.groups), "AnimationStates") if doc.groups else None
        for name in sorted(base.animations.keys() | doc.animations.keys()):
            anim = doc.animations.get(name)
            if base.animations.get(name) != anim:
                path = f"{target}/Animations/{name}.json"
                workspace.safe(self.root, path)
                changes[path] = self.serialize(anim, "Animation") if anim else None
        count = changed_pixels(base, doc)
        for name in sorted(base.images.keys() | doc.images.keys()):
            before, after = base.images.get(name), doc.images.get(name)
            if before is after:
                continue
            if not np.array_equal(before, after):
                path = f"{target}/Elements/{name}.png"
                workspace.safe(self.root, path)
                changes[path] = encode(after) if after is not None else None
                if after is not None and not np.array_equal(decode(changes[path], doc.project.get("limits", {})), after):
                    raise Problem("WRITE_FAILED", "PNG の再検証に失敗しました", 4)
        return changes, count

    def persist(self, session, backup=True, changes=None):
        session.check_editable()
        base = session.base

        def verify():
            self.check(base.target, base.revision)
            for path, expected in session.doc.inputs.items():
                if not Path(path).is_file() or workspace.digest(Path(path).read_bytes()) != expected:
                    raise conflict()
            name = session.doc.binding["name"]
            if name and self.palettes().get(name) != session.doc.palettes.get(name):
                raise conflict()

        verify()
        if changes is None:
            changes, _ = self.plan(session)
        if not changes:
            return
        files = workspace.inventory(self.root, base.target)
        if workspace.revision(files) != base.revision:
            raise conflict()
        try:
            save_files(self.root, changes, verify, backup=backup)
        except OSError as exc:
            raise Problem("WRITE_FAILED", f"保存できません {exc}", 4) from exc
        current = workspace.revision(workspace.inventory(self.root, base.target))
        session.base = session.doc = replace(session.doc, inputs={}, revision=current)
        for entry in session.entries():
            entry.states = [replace(state, inputs={}) for state in entry.states]

    @staticmethod
    def read_png(path):
        return decode(Path(path).read_bytes(), {}, material=False)

    @staticmethod
    def output(path, pixels):
        dest = Path(path)
        if dest.suffix.lower() != ".png" or any(
            p.name.lower() in ("elements", ".spritemaster") for p in dest.resolve().parents
        ):
            raise Problem("INVALID_ARGUMENT", "出力先には素材以外の PNG を指定してください", 2)
        raw = encode(pixels)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            with dest.open("xb") as file:
                file.write(raw)
        except OSError as exc:
            raise Problem("WRITE_FAILED", f"新規 PNG を作成できません {dest}", 4) from exc


def changed_pixels(base, doc):
    prior = {token: k for k, token in base.identities.items()}
    pairs = {k: prior[token] for k, token in doc.identities.items() if token in prior}
    remaining = base.images.keys()-set(pairs.values())
    for name in doc.images.keys()-pairs.keys():
        if name in remaining:
            pairs[name] = name
    count = sum(base.images[k].size//4 for k in base.images.keys()-set(pairs.values()))
    for key, data in doc.images.items():
        if key not in pairs:
            count += data.size//4
            continue
        old = base.images[pairs[key]]
        if old is data:
            continue
        h, w = map(min, old.shape[:2], data.shape[:2])
        count += (data.size+old.size)//4-2*w*h
        count += int(np.count_nonzero((old[:h, :w] != data[:h, :w]).any(axis=2)))
    return count
