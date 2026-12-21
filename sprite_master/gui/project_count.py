"""開いているプロジェクトにある、有効な制作データの数の表示。"""

from PySide6.QtWidgets import QLabel

from ..adapters import workspace
from ..core.model import Problem

KINDS = ("CompositeSprite", "複合スプライト"), ("Particle", "パーティクル")


class ProjectCount(QLabel):
    """定義の形式が正しいものだけを数える。変わっていない定義は読み直さない。"""

    def __init__(self, root):
        super().__init__()
        self.root = root
        self.known = {}
        self.setContentsMargins(8, 0, 8, 0)

    def kind(self, item):
        path = workspace.safe(self.root, f"{item['path']}/{item['name']}.json")
        stat = path.stat()
        mark = stat.st_mtime_ns, stat.st_size
        old = self.known.get(item["path"])
        if old and old[0] == mark:
            return old
        try:
            return mark, workspace.definition(path.read_bytes())["type"]
        except Problem:
            return mark, None

    def refresh(self):
        found = {}
        try:
            for item in workspace.discover(self.root):
                try:
                    found[item["path"]] = self.kind(item)
                except (OSError, Problem):
                    continue            # 数えている間に消えたものなど
        except (OSError, Problem):
            return                      # 一覧を読めない間は、前の表示を残す
        self.known = found
        kinds = [kind for _, kind in found.values()]
        self.setText("　".join(f"{title} {kinds.count(key)}" for key, title in KINDS))
