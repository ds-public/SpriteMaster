"""プロジェクトの共通データ（共通パレットと設定）を保留し、保存と各タブの参照を同期する。"""

from dataclasses import replace
import json

from ..core.checks import inspect
from ..core.colors import VERSION
from ..core.images import dimensions
from ..core.model import NAME_LENGTH, Problem, Snapshot
from ..core.palettes import CLEAR, full_title, rename_ref
from ..core.structure import edit
from .editing import apply, save_session

PROJECT = "プロジェクト（共通パレットと設定）"
# プロジェクト名と説明の文字数の上限。Project.schema.json と揃える


def references(tab):
    yield tab.base.binding["name"]
    yield tab.doc.binding["name"]
    for entry in tab.entries():
        for state in entry.states:
            yield state.binding["name"]


def record(ops):
    return json.dumps(dict(type="Operations", formatVersion=VERSION, operations=ops)).encode()


def difference(before, after):
    """before のパレット一式を after に変える操作の列。"""
    ops = [dict(type="DeletePalette", palette=name) for name in sorted(before.keys()-after.keys())]
    for name in sorted(after):
        old, new = before.get(name), after[name]
        if not old:
            ops.append(dict(type="CreatePalette", palette=name, maxColors=new["maxColors"], colors=new["colors"])
                       | {k: new[k] for k in ("name", "memo") if k in new})
        elif old != new:
            if old.get("name") != new.get("name"):
                ops.append(dict(type="SetPaletteName", palette=name, name=new.get("name", "")))
            if old.get("memo") != new.get("memo"):
                ops.append(dict(type="SetPaletteMemo", palette=name, memo=new.get("memo", "")))
            size, limit = max(old["maxColors"], new["maxColors"]), dict(type="SetPaletteLimit", palette=name, maxColors=new["maxColors"])
            blank = dict(name="", color=CLEAR)
            pairs = [(i, *((p["colors"]+[blank]*size)[i] for p in (old, new))) for i in range(size)]
            if size > old["maxColors"]:
                ops.append(limit)
            slot = lambda i: dict(palette=name, colorIndex=i)
            # 名前を交換しても途中で重複しないよう、変わる名前を先に空にする
            ops.extend(dict(slot(i), type="RenamePaletteColor", newName="") for i, a, b in pairs
                       if a["name"] and a["name"] != b["name"])
            for i, a, b in pairs:
                if a["color"] != b["color"]:
                    ops.append(dict(slot(i), type="SetPaletteColor", color=b["color"]))
                if b["name"] and a["name"] != b["name"]:
                    ops.append(dict(slot(i), type="RenamePaletteColor", newName=b["name"]))
            if size > new["maxColors"]:
                ops.append(limit)
    return ops


class Shared:
    """変更は save まで画面側だけで持つ。改名だけは他のファイルの参照も変えるため、すぐに保存する。"""

    def __init__(self, storage, tabs):
        self.storage, self.tabs = storage, tabs
        self.undo, self.redo = [], []
        # 壊れたパレットがあっても画面は開けるよう、最初に必要になったときに読む
        self.saved = None
        self.current, self.project = {}, {}
        # この画面で自動保存したか、読み込んだか
        self.drafted = False

    @property
    def dirty(self):
        return self.saved is not None and (self.current, self.project) != self.saved

    @property
    def settings_dirty(self):
        return self.saved is not None and self.project != self.saved[1]

    def needs(self, name):
        """パレット name を使う対象を保存する前に、プロジェクトの保存が必要か。"""
        return self.settings_dirty or self.dirty and self.current.get(name) != self.saved[0].get(name)

    def disk(self):
        with self.storage.access():
            return self.storage.palettes(), self.storage.project()

    def load(self):
        """未保存の変更がなければ、保存済みの内容に合わせる。"""
        if self.dirty:
            return
        found = self.disk()
        if found != self.saved:
            self.undo.clear()
            self.redo.clear()
        self.saved = found
        self.current, self.project = found

    def adopt(self, tab):
        """開いた直後のタブへ、未保存の共通データを反映する。"""
        self.load()
        self.sync([tab])

    def editable(self):
        return [tab for tab in self.tabs if tab.doc.readonly != "ATLAS_READ_ONLY"]

    def sync(self, tabs=None, old=None, new=None, fresh=()):
        for tab in self.editable() if tabs is None else tabs:
            if tab.doc.readonly == "ATLAS_READ_ONLY":
                continue
            revision = self.storage.revision(tab.base.target) if tab in fresh else tab.base.revision

            def update(doc, include=True):
                return replace(doc, editor=rename_ref(doc.editor, old, new) if old else doc.editor,
                               project=self.project, revision=revision,
                               palettes=self.current if include else {})

            tab.base, tab.doc = update(tab.base), update(tab.doc)
            for item in tab.entries():
                item.states = [update(state, False) for state in item.states]
            tab.refresh()

    def evaluate(self, ops):
        doc = Snapshot(".", {"elements": []}, {}, {}, self.project, "", palettes=self.current)
        for op in ops:
            source = op.get("source")
            context = {"imports": {source: self.storage.import_palette(source)}} if source else {}
            doc, _ = edit(doc, op, None, [], context)
        return doc.palettes, doc.project

    def execute(self, ops, agree, direction=0):
        """共通パレットの操作。改名以外は保留する。"""
        if self.saved is None:
            self.load()
        ops = self.storage.operation(".", None, record(ops))[0]
        before = self.current
        if any(op["type"] == "RenamePalette" for op in ops):
            if len(ops) != 1:
                raise Problem("INVALID_ARGUMENT", "改名は単独で指定してください", 2)
            old, new = ops[0]["palette"], ops[0]["newName"]
            if not self.rename(ops, old, new, agree):
                return False
            back = dict(ops[0], palette=new, newName=old)
            for field in {"name", "memo"} & back.keys():
                back[field] = before[old].get(field, "")
            inverse, forward = [back], ops
        else:
            after, _ = self.evaluate(ops)
            if after == before:
                return False
            self.check_names(before, after)
            if any(op["type"] == "DeletePalette" for op in ops) and not agree([]):
                return False
            self.current = after
            self.sync()
            inverse, forward = difference(after, before), difference(before, after)
        if direction == 0:
            self.undo.append((inverse, forward))
            self.redo.clear()
        return True

    def check_names(self, before, after):
        for name in before.keys()-after.keys():
            used = [tab.doc.target for tab in self.tabs if name in references(tab)]
            if used:
                raise Problem("PALETTE_IN_USE", "参照中（履歴を含む） " + ", ".join(used))
            used = self.storage.palette_users(name)
            if used:
                raise Problem("PALETTE_IN_USE", "参照中 " + ", ".join(used))
        # Windows では大文字と小文字だけが違うファイルを、削除と作成の 1 回の保存で入れ替えられない
        removed = {name.casefold() for name in self.saved[0].keys()-after.keys()}
        for name in after.keys()-self.saved[0].keys():
            if name.casefold() in removed:
                raise Problem("ALREADY_EXISTS", f"{full_title(name, after[name])} は削除したパレットと同じ ID です。先にプロジェクトを保存してください")

    def refusal(self, key):
        """新しいパレットの ID に key を使えない理由。"""
        if key.casefold() in {name.casefold() for name in self.current}:
            return "同じ ID のパレットがあります（大文字と小文字は区別しません）"
        if self.saved and key.casefold() in {name.casefold() for name in self.saved[0].keys()-self.current.keys()}:
            return "削除したパレットと同じ ID です。先にプロジェクトを保存してください"
        try:
            self.storage.palette_path(key)
        except Problem:
            return "この ID は Windows が予約しているため使えません"
        return ""

    def rename(self, ops, old, new, agree):
        self.evaluate(ops)
        affected = [tab for tab in self.tabs if tab.dirty and old in (tab.base.binding["name"], tab.doc.binding["name"])]
        paths = [PROJECT]*self.dirty + [tab.doc.target for tab in affected]
        if paths and not agree(paths):
            return False
        self.save()
        for tab in affected:
            save_session(self.storage, tab)
        self.write(ops, old, new)
        return True

    def change_settings(self, values):
        """プロジェクト設定を保留する。開いているタブが新しい上限に収まらなければ変更しない。"""
        if self.saved is None:
            self.load()
        ops = self.storage.operation(".", None, record([dict(type="SetProject", values=values)]))[0]
        _, project = self.evaluate(ops)
        if project == self.project:
            return False
        for tab in self.editable():
            doc = replace(tab.doc, project=project).check()
            for pixels in doc.images.values():
                dimensions(doc, pixels.shape[1], pixels.shape[0])
            inspect(doc, unused=False)
        self.project = project
        self.sync()
        return True

    def pending(self):
        """保存済みの内容を、いまの内容に変える操作の列。"""
        if not self.dirty:
            return []
        values = {k: v for k, v in self.project.items() if k not in ("type", "formatVersion")}
        return [dict(type="SetProject", values=values)]*self.settings_dirty + difference(self.saved[0], self.current)

    def save(self, backup=True, complete=False):
        """未保存の変更を保存する。complete なら、変更がなくても管理ファイル（*.sm.json）を揃える。"""
        ops = self.pending()
        if (ops or complete) and not self.storage.filed():
            # 以前の名前の設定ファイルしかないか、設定ファイルのないプロジェクト
            self.load()
            if "name" not in self.project:
                self.change_settings(dict(name=self.storage.root.name[:NAME_LENGTH] or "Project"))
            ops = self.pending()
        if not ops:
            return False
        self.write(ops, backup=backup)
        self.storage.keep_draft(None)
        return True

    def write(self, ops, old=None, new=None, backup=True):
        raw = record(ops)
        if self.disk() != self.saved:
            raise Problem("EXTERNAL_MODIFICATION", "共通パレットか設定が、ほかの場所で変更されています", 6)
        # 外部で変わったタブは照合値を更新せず、そのタブの保存時に知らせる
        fresh = [tab for tab in self.editable() if self.unchanged(tab)]
        plan = apply(self.storage, ".", raw, {"dry-run": True}, owned=True)
        apply(self.storage, ".", raw, {"confirm": True, "expect-revision": plan["revision"],
                                       "expect-operation-hash": plan["operationHash"]}
              | ({} if backup else {"no-backup": True}), owned=True)
        self.saved = self.disk()
        self.current, self.project = self.saved
        self.sync(old=old, new=new, fresh=fresh)

    def unchanged(self, tab):
        try:
            self.storage.check(tab.base.target, tab.base.revision)
            return True
        except Problem:
            return False

    def reload(self):
        """未保存の変更を捨て、保存済みの内容を読み直す。"""
        found = self.disk()
        lost = [tab.doc.target for tab in self.editable()
                if any(name and name in self.current and name not in found[0] for name in references(tab))]
        if lost:
            raise Problem("PALETTE_IN_USE", "読み直すとなくなるパレットを使用中です　" + ", ".join(lost))
        self.saved = found
        self.current, self.project = found
        self.undo.clear()
        self.redo.clear()
        self.sync()
        self.storage.keep_draft(None)

    def autosave(self):
        ops = self.pending()
        if ops:
            self.storage.keep_draft(record(ops))
            self.drafted = True
        elif self.drafted:
            # 起動時に読み込まなかったものは、次に保存するまで残す
            self.storage.keep_draft(None)
            self.drafted = False

    def restore(self, raw):
        """異常終了の前に自動保存した変更を、未保存の状態で戻す。"""
        self.load()
        self.current, self.project = self.evaluate(self.storage.operation(".", None, raw)[0])
        self.drafted = True
        self.sync()

    def history(self, redo, agree):
        source, dest = (self.redo, self.undo) if redo else (self.undo, self.redo)
        if source and self.execute(source[-1][redo], agree, 1):
            dest.append(source.pop())
