"""配布候補のコマンド別の応答と全操作の拒否時の不変性。"""

import sys
import pytest

from sprite_master.adapters import generations
from sprite_master.adapters.json_io import load_schema
from sprite_master.adapters.workspace import checked, inventory
from sprite_master.application.editing import apply, open_session
from sprite_master.bootstrap import main
from sprite_master.core.model import Problem
from test_p2 import work, ops
from test_p4 import motion, STROKE
from test_p8_files import build

COMMANDS = load_schema("CommandResult")["then"]["properties"]["command"]["enum"]
OPERATIONS = [i["$ref"].split("/")[-1] for i in load_schema("Operations")["properties"]["operations"]["items"]["oneOf"]]


@pytest.mark.parametrize("name", COMMANDS)
def test_cli_pair(name, motion, capsys, monkeypatch):
    root = motion.root
    monkeypatch.chdir(root)
    image = "Mini/Elements/Dot.png"
    params = {
        "version": [], "schema": ["Animation"], "capabilities": [], "help": [], "list": [],
        "create": ["New"], "duplicate": ["Mini", "--to", "Copy"], "rename": ["Mini", "--name", "Unit"],
        "hit": ["Mini", "--point", "0,0"], "compare": [image, image],
        "events": ["Mini", "--animation", "Motion", "--from", "0", "--to", "60"],
        "pose": ["Mini", "--animation", "Motion", "--frame", "0"], "palette": [], "get": ["Mini", "--element", "Dot"],
        "import": ["Mini", "--image", "Example.png"], "apply": ["Mini", "--input", "Edit.json"],
        "pixels": ["Mini", "--image", "Dot"], "render": ["Mini", "--output", "Result.png"],
        "export": ["Mini", "--format", "atlas", "--output", "Build/Mini"],
        "simulate": ["Fire"], "migrate": [], "work": ["status"],
        "states-run": ["Mini", "--group", "Game", "--to", "10"],
    }
    if name == "simulate":
        build(root)
    if name == "states-run":
        apply(motion, "Mini", ops(dict(type="CreateStateGroup", group=dict(id="Game"))), {})
    if name in ("restore", "recover"):
        session = open_session(motion, "Mini")
        session.change([STROKE], None)
        token = generations.autosave(motion, session) if name == "recover" else generations.command(
            motion, "Mini", "backup", {})["id"]
        params[name] = ["Mini", "--id", token, "--confirm"]
    (root/"Example.png").write_bytes((root/image).read_bytes())
    (root/"Edit.json").write_bytes(ops(STROKE))
    for expected, args in [(2, ["--unknown-option"]), (0, params.get(name, ["Mini"]))]:
        monkeypatch.setattr(sys, "argv", ["sm", name, *args, "--json"])
        status = main()
        out, err = capsys.readouterr()
        assert status == expected, (out, err)
        answer = checked(out.encode(), "CommandResult")
        assert answer["command"] == name and answer["exitCode"] == expected
        if name == "restore" and not expected:
            assert not answer["data"]["changed"] and answer["data"]["affectedElements"] == []


@pytest.mark.parametrize("operation", OPERATIONS)
def test_invalid_operation(operation, motion):
    before = inventory(motion.root, "Mini")
    with pytest.raises(Problem) as exc:
        apply(motion, "Mini", ops(dict(type=operation, unknownField=True)), {})
    assert exc.value.status == 3
    assert inventory(motion.root, "Mini") == before


@pytest.mark.parametrize("fault,status", [(RuntimeError(), 1), (OSError(), 4), (KeyboardInterrupt(), 130)])
def test_export_failure(work, monkeypatch, capsys, fault, status):
    from sprite_master.adapters import delivery

    def fail(*args):
        raise fault

    monkeypatch.setattr(delivery, "commit", fail)
    monkeypatch.chdir(work)
    monkeypatch.setattr(sys, "argv", ["sm", "export", "Tree", "--format", "atlas",
                                      "--output", "Build/Tree", "--json"])
    assert main() == status
    answer = checked(capsys.readouterr().out.encode(), "CommandResult")
    assert answer["exitCode"] == status and not (work/"Build").exists()
