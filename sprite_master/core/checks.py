"""種類に応じた定義全体の検査。続行できる問題だけを (code, 内容) で返す。"""

from . import motion, particles, states


def inspect(doc, unused=True):
    issues = [("ORPHAN_TRACK", m) for m in motion.validate(doc)]
    if doc.particle:
        # 欠落参照は particles 側でエラーになるため、警告として重ねて返さない。
        issues = particles.validate(doc)
    issues = issues+states.validate(doc)
    return [i for i in issues if unused or not i[0].startswith("UNUSED_")]
