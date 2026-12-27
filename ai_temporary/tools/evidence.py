"""候補の JUnit 記録から試験対応表の実行証跡を生成する。"""

import csv
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]


def locate(kind, name, case, stage):
    if kind == "JSON":
        return "contract", "j01"
    if kind == "CLI":
        return "p7_contract", f"cli_pair[{name}]"
    if kind == "Ease":
        return "p4", f"easing[{name}-"
    if case.endswith("-NG"):
        return "p7_contract", f"invalid_operation[{name}]"
    if name == "SetPixel":
        return "p3", "history"
    if stage == "P2":
        return "structure", "create" if name == "CreateSprite" else "bulk"
    if stage == "P3":
        return "p3_batch", "all"
    if stage == "P4":
        return "p4", "all_ops"
    if stage == "P5":
        if name in ("DuplicateSprite", "RenameSprite"):
            return "p5", "paths"
        if name in ("ReplaceElementReferences", "RemoveOrphanTracks", "DeleteUnusedImages"):
            return "p5", "cleanup"
        return "p5", "settings"
    raise ValueError(name)


def passed(path):
    tree = ET.parse(path)
    if any(int(s.get(key, "0")) for s in tree.iter("testsuite") for key in ("errors", "failures", "skipped")):
        raise ValueError(f"失敗または未実施あり {path}")
    return {(test.get("classname").split(".")[-1], test.get("name"))
            for test in tree.iter("testcase")
            if not any(test.find(key) is not None for key in ("failure", "error", "skipped"))}


def main():
    environments = ("win", "off", "cli")
    results = [passed(ROOT/"ai_temporary/p7"/(key+".xml")) for key in environments]
    matrix = (ROOT/"documents/12-TestMatrix.md").read_text("utf8").splitlines()[6:]
    with (ROOT/"documents/records/P7Evidence.csv").open("w", encoding="utf8", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(["ID", "試験", *environments])
        for line in matrix:
            kind, name, case, _, stage, _ = line.strip("|").strip().split(" | ")
            module, test = locate(kind, name, case, stage)
            prefix = "test_"+test
            statuses = []
            for suite in results:
                matches = [n for m, n in suite if m == "test_"+module and
                           (n == prefix or n.startswith(prefix if prefix.endswith("-") else prefix+"["))]
                statuses.append("実行済" if matches else "要確認")
            writer.writerow([case, f"test_{module}.py::{prefix}" + ("*]" if prefix.endswith("-") else ""),
                             *statuses])


if __name__ == "__main__":
    main()
