"""同梱定義と CLI の入出力を別プロセスで確認する。"""

import shutil
import subprocess
import sys

import pytest
from jsonschema import Draft202012Validator

from sprite_master.adapters.json_io import SCHEMA_DIR, SCHEMA_NAMES, load_schema, parse_json

ROOT = SCHEMA_DIR.parents[1]


def invoke(cwd, *args, status=0, root=ROOT):
    result = subprocess.run(
        [sys.executable, str(root / "spritemaster.py"), *args, "--json"],
        cwd=cwd, capture_output=True, timeout=30,
    )
    assert result.returncode == status, (result.stderr, result.stdout)
    assert result.stdout.endswith(b"\n") and b"\r" not in result.stdout
    if "--pretty" not in args:
        assert result.stdout.count(b"\n") == 1
    response = parse_json(result.stdout)
    Draft202012Validator(load_schema("CommandResult")).validate(response)
    assert response["exitCode"] == status
    return response


def test_commands(tmp_path):
    other = tmp_path / "別の 場所"
    fake = other / "documents" / "Schemas"
    fake.mkdir(parents=True)
    for name in SCHEMA_NAMES:
        (fake / f"{name}.schema.json").write_text("{}", encoding="utf-8")
    for cwd in (ROOT, other):
        assert invoke(cwd, "version")["data"]["formatVersions"] == [1, 2]
        assert "schema TYPE" in invoke(cwd, "help", "schema")["data"]["usage"]
        for name in SCHEMA_NAMES:
            assert invoke(cwd, "schema", name)["data"]["schema"] == load_schema(name)
    assert "version" in invoke(other, "help")["data"]["usage"]
    assert invoke(other, "version", "--help", "--pretty")["command"] == "help"
    for args in [
        ["version", "--input"], ["help", "missing"], ["schema", "UnknownType"],
        ["schema", "../Project"], ["schema"], ["unknown-command"], ["version", "extra"],
    ]:
        assert invoke(other, *args, status=2)["errors"][0]["code"] == "INVALID_ARGUMENT"


def test_no_qt():
    script = (
        "import sys; from sprite_master.bootstrap import main; "
        "sys.argv = ['spritemaster.py', 'version', '--json']; "
        "assert main() == 0 and 'PySide6' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", script], cwd=ROOT, check=True, timeout=30)


def test_broken_distribution(tmp_path):
    shutil.copy(ROOT / "spritemaster.py", tmp_path)
    shutil.copytree(ROOT / "sprite_master", tmp_path / "sprite_master")
    path = tmp_path / "documents" / "Schemas" / "Project.schema.json"
    path.parent.mkdir(parents=True)
    for content in (None, b"{", b'{"type":42}'):
        if content:
            path.write_bytes(content)
        result = invoke(ROOT, "schema", "Project", status=4, root=tmp_path)
        assert result["errors"][0]["code"] == "READ_FAILED"
