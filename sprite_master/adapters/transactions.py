"""正式ファイルを変更する前に、全件を退避して状態記録を置換する。"""

import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from datetime import datetime, timezone

from ..core.model import Problem
from .workspace import DRAFT, checked, project_file, safe, unstamped


def fingerprint(data):
    return None if data is None else "sha256:" + hashlib.sha256(data).hexdigest()


def content(path):
    return path.read_bytes() if path.exists() else None


def replace(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        name = temp.name
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
            temp.close()
            os.replace(name, path)
        finally:
            temp.close()
            if os.path.exists(name):
                os.unlink(name)


def _target(root, name, move=None):
    if move:
        if name == "@settings":
            return safe(root, ".SpriteMaster/Settings.json")
        if re.fullmatch("@export/[a-f0-9]{64}", name):
            return safe(root, ".SpriteMaster/Exports/"+name.split("/")[1]+".json")
        if re.fullmatch("@generation/[a-f0-9]{32}", name):
            return safe(root, ".SpriteMaster/Generations/"+name.split("/")[1]+"/Generation.json")
    if name.startswith("@"):
        raise Problem("INVALID_TRANSACTION", name, 4)
    path = safe(root, name)
    if (name.split("/")[0].lower() == ".spritemaster"
            or path.suffix.lower() not in (".png", ".json")):
        raise Problem("INVALID_TRANSACTION", f"制作ファイル以外は変更できません {name}", 4)
    return path


def _verify(path, *allowed):
    data = content(path)
    if fingerprint(data) not in allowed:
        raise Problem("EXTERNAL_MODIFICATION", f"内容が一致しません {path}", 6)
    return data


def _state(folder, record, state):
    record["state"] = state
    raw = (json.dumps(record, ensure_ascii=False, indent="\t") + "\n").encode()
    checked(raw, record["type"])
    replace(folder / "Transaction.json", raw)


def _finish(folder):
    # 一覧から原子的に外してから削除し、中断しても部分的な退避を復旧に使わない。
    retired = folder.parent.parent / (".done-" + uuid.uuid4().hex)
    folder.rename(retired)
    shutil.rmtree(retired)


def recover(root, *, readonly=False, checkpoint=lambda phase: None):
    parent = safe(root, ".SpriteMaster/Transactions")
    if not parent.exists():
        return
    for entry in sorted(parent.iterdir()):
        if readonly:
            raise Problem("RECOVERY_REQUIRED", f"復旧が必要です {entry}", 5)
        folder = safe(parent, entry.name)
        raw = safe(folder, "Transaction.json").read_bytes()
        try:
            move = json.loads(raw).get("type") == "MoveTransaction"
        except (ValueError, AttributeError) as exc:
            raise Problem("INVALID_TRANSACTION", str(folder), 4) from exc
        record = checked(raw, "MoveTransaction" if move else "Transaction")
        files = record["files"]
        if record["id"] != entry.name or len({f["path"].casefold() for f in files}) != len(files):
            raise Problem("INVALID_TRANSACTION", str(entry), 4)
        state = record["state"]
        if move:
            by_name = {r["path"]: r for r in files}
            for field, missing in (("source", "modifiedHash"), ("destination", "originalHash")):
                target = record[field]
                path = safe(root, target)
                key = target+"/"+path.name+".json"
                if (target.split("/")[0].lower() in (".spritemaster", "palettes")
                        or not re.fullmatch("[a-zA-Z0-9_-]+", path.name)
                        or key not in by_name or by_name[key][missing] is not None):
                    raise Problem("INVALID_TRANSACTION", key, 4)
        # 全件の照合が終わるまで復元を始めない。
        for row in files:
            name = row["path"]
            before, after = row["originalHash"], row["modifiedHash"]
            _verify(safe(folder, "Original/" + name), before)
            _verify(safe(folder, "Modified/" + name), after)
            allowed = {"Prepared": (before,), "Applying": (before, after), "Committed": (after,)}
            _verify(_target(root, name, move), *allowed[state])
        if state == "Applying":
            for row in files:
                name = row["path"]
                data = _verify(safe(folder, "Original/" + name), row["originalHash"])
                dest = _target(root, name, move)
                current = _verify(dest, row["originalHash"], row["modifiedHash"])
                if current != data:
                    replace(dest, data)
                    _verify(dest, row["originalHash"])
                    checkpoint("Restored")
        if move:
            from .relocation import clean
            if state != "Prepared":
                clean(root, record["source" if state == "Committed" else "destination"])
        _finish(folder)


def _stamp(root, changes, move):
    """実際に変わるファイルだけを残し、管理ファイルがあれば保存した日時を加える。"""
    name = project_file(root, saving=True)
    path = safe(root, name)
    result = {}
    for key, data in changes.items():
        old = content(_target(root, key, move))
        same = old is not None and data is not None and unstamped(old) == unstamped(data) if key == name else old == data
        if not same:
            result[key] = data
    raw = result.get(name, content(path))
    if result and raw is not None:
        result[name] = unstamped(raw, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    return result


def _waiting_draft(root, changes):
    """設定を変えない保存で、管理ファイルの更新日時だけが新しくなる場合の、未保存の設定の自動保存。"""
    name = project_file(root, saving=True)
    draft, project = safe(root, DRAFT), safe(root, name)
    if name not in changes and draft.exists() and project.exists() and draft.stat().st_mtime > project.stat().st_mtime:
        return draft


def save_files(root, changes, verify, *, backup=True, checkpoint=lambda phase: None, move=None):
    """changes はルート相対パスと変更後バイト列。削除は None。呼び出し側で排他する。"""
    draft = _waiting_draft(root, changes)
    changes = _stamp(root, changes, move)
    if not changes:
        return
    token = uuid.uuid4().hex
    active = safe(root, ".SpriteMaster/Transactions/" + token)
    active.parent.mkdir(parents=True, exist_ok=True)
    staging = safe(root, ".SpriteMaster/.prepare-" + token)
    staging.mkdir()
    rows = []
    record = dict(type="Transaction", formatVersion=1, id=token, files=rows)
    if move:
        record.update(type="MoveTransaction", source=move[0], destination=move[1])
    try:
        for name, data in changes.items():
            old = content(_target(root, name, move))
            if old == data:
                continue
            row = dict(path=name, originalHash=fingerprint(old), modifiedHash=fingerprint(data))
            rows.append(row)
            for section, raw in (("Original", old), ("Modified", data)):
                if raw is not None:
                    path = safe(staging, section + "/" + name)
                    replace(path, raw)
                    _verify(path, fingerprint(raw))
        if not rows:
            return
        _state(staging, record, "Prepared")
        staging.rename(active)
        checkpoint("Prepared")
        verify()
        if backup and (active / "Original").exists():
            from .generations import capture
            from .workspace import discover
            targets = [item["path"] for item in discover(root)
                       if any(n.startswith(item["path"]+"/") for n in changes)]
            for target in targets:
                capture(root, target)
            if not targets:
                shutil.copytree(active / "Original", safe(root, ".SpriteMaster/Backups/" + token))
        verify()
        _state(active, record, "Applying")
        checkpoint("Applying")
        for row in rows:
            name = row["path"]
            data = _verify(safe(active, "Modified/" + name), row["modifiedHash"])
            dest = _target(root, name, move)
            _verify(dest, row["originalHash"])
            replace(dest, data)
            checkpoint("Applied")
        for row in rows:
            _verify(_target(root, row["path"], move), row["modifiedHash"])
        _state(active, record, "Committed")
    except BaseException:
        if active.exists() and record["state"] != "Prepared":
            recover(root)
        elif active.exists():
            _finish(active)
        raise
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    if draft:
        os.utime(draft)             # 次の起動で、保存済みより古いとみなして捨てないようにする
    checkpoint("Committed")
    _finish(active)
