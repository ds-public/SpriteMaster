"""要素の項目別ロック。画面での誤操作だけを防ぎ、共通の編集処理と AI の操作は制限しない。"""

from copy import deepcopy
from dataclasses import replace

TITLES = dict(position="位置", size="サイズ", anchor="アンカー", pivot="ピボット", rotation="角度", scale="倍率",
              priority="優先度")
DEFAULT = ("size", "anchor", "pivot", "priority")       # 記録のない要素。めったに変えず、変わると表示が大きく崩れる項目


def locked(doc, key):
    return doc.locks.get("fields", {}).get(key, DEFAULT)


def request(key, fields):
    """指定した項目だけをロックした状態にする操作。"""
    return dict(type="SetEditor", values=dict(locks=dict(fields={key: list(fields)})))


def follow(after, op, copies):
    """改名・複製・削除に、ロックの記録を追従させる。"""
    table = after.locks.get("fields")
    if not table or op["type"] == "SetEditor":
        return after
    renamed = {op["elementId"]: op["newId"]} if op["type"] == "RenameElement" else {}
    result = {renamed.get(key, key): fields for key, fields in table.items()}
    for ids in copies:
        result |= {new: table[old] for old, new in ids.items() if old in table}
    result = {key: fields for key, fields in result.items() if key in after.nodes}
    if result == table:
        return after
    editor = deepcopy(after.editor)
    editor["locks"]["fields"] = result
    if not result:
        del editor["locks"]["fields"]
        if not editor["locks"]:
            del editor["locks"]
    return replace(after, editor=editor)
