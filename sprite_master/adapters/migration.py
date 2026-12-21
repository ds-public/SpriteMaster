"""プロジェクトフォルダ内の formatVersion 1 のファイルを、現在の色表記へ一括変換する。"""

from ..core.model import Problem
from . import workspace as ws
from .transactions import save_files


def plan(root):
    """対象ごとの (元の内容, 変更後) と、変換しない読み取り専用の出力を返す。"""
    groups, skipped = [], []
    catalog = ws.catalog(root)
    ws.palettes(catalog)
    groups.append((catalog, {k: ws.upgraded(catalog[k], "Palette") for k in ws.outdated(catalog)}))
    for item in ws.discover(root):
        target = item["path"]
        files = {k: v for k, v in ws.inventory(root, target).items() if k.startswith(target+"/")}
        main = f"{target}/{item['name']}.json"
        try:
            data = ws.definition(files[main])
            old = ws.outdated(files)
            if "atlas_image" in data:
                skipped += old
                continue
            changes = {k: ws.upgraded(files[k], data["type"] if k == main else "Animation") for k in old}
        except Problem as exc:
            raise Problem(exc.code, f"{target}　{exc}", exc.status) from exc
        groups.append((files, changes))
    return [(files, changes) for files, changes in groups if changes], skipped


def migrate(storage, dry=False):
    """全件を検査してから、対象ごとにバックアップと復旧記録を付けて置換する。途中で止まっても再実行で続けられる。"""
    root = storage.root
    with storage.access(write=not dry):
        groups, skipped = plan(root)
        result = dict(changed=bool(groups), dryRun=dry, committed=False, skippedFiles=skipped,
                      modifiedFiles=[path for _, changes in groups for path in changes])
        if dry:
            return result
        for files, changes in groups:
            def verify(files=files, changes=changes):
                if any(ws.safe(root, path).read_bytes() != files[path] for path in changes):
                    raise Problem("EXTERNAL_MODIFICATION", "変換中にファイルが変更されました", 6)

            save_files(root, changes, verify)
        result["committed"] = bool(groups)
        return result
