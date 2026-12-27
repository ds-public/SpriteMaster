"""展開した配布物だけで CLI と GUI を確認する。"""

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile


def check(folder, gui):
    with ZipFile(Path(__file__).resolve().parents[2]/"ai_temporary/p7/SpriteMaster-candidate.zip") as archive:
        archive.extractall(folder)
    app = folder/"SpriteMaster"
    for line in (app/"SHA256SUMS.txt").read_text("utf8").splitlines():
        digest, name = line.split("  ", 1)
        assert sha256((app/name).read_bytes()).hexdigest() == digest
    work = folder/"SpriteWork"
    shutil.copytree(app/"Samples/Standard", work)
    if gui:
        code = """
from PySide6.QtWidgets import QApplication
from sprite_master.gui.window import Window
from sprite_master.adapters.storage import Storage
from sprite_master.gui import personal
personal.moved.add(personal.FOLDER/personal.FILE)       # 利用者の以前の設定を、一時的な写しへ移さない
app = QApplication([])
with Storage('../SpriteWork').editor() as store:
    win = Window(store)
    assert win.load('Tree')
    assert win.load('Character')
    win.management.show_window()
    app.processEvents()
    assert win.isVisible() and win.preview.frame().size
    assert win.load('Effects/Campfire')
    win.preview.frame()
    assert win.session.play.running
    win.close()
"""
        subprocess.run([shutil.which("python"), "-c", code], cwd=app, check=True, timeout=30)
        return

    def invoke(command, *args):
        result = subprocess.run([str(app/"spritemaster.cmd"), command, *args, "--root", str(work), "--json"],
                                cwd=folder, capture_output=True, timeout=30)
        if result.returncode:
            raise ValueError(command, result.stdout, result.stderr)
        return json.loads(result.stdout)["data"]

    assert invoke("list")["count"] == 5
    assert invoke("list", "--type", "particle")["count"] == 2
    invoke("validate", "Character")
    invoke("validate", "Tree")
    invoke("render", "Tree", "--screen", "64x64", "--output", "TreeView.png")
    args = "Tree", "--format", "atlas", "--output", "Build/Tree", "--verify"
    plan = invoke("export", *args, "--dry-run")
    invoke("export", *args, "--expect-revision", plan["revision"], "--expect-operation-hash", plan["operationHash"])
    invoke("import", "Copy", "--atlas", "Build/Tree/Tree.json")
    invoke("validate", "Copy")
    fire = "Effects/Campfire"
    invoke("validate", fire)
    assert invoke("simulate", fire, "--behavior", "Burn", "--time", "0.5")["count"]
    invoke("render", fire, "--behavior", "Burn", "--time", "0.5", "--output", "Fire.png")
    invoke("export", fire, "--format", "atlas", "--output", "Build/Campfire", "--verify")
    token = invoke("backup", "Tree")["id"]
    assert invoke("backups", "Tree")["items"]
    command = "Tree", "--id", token
    assert not invoke("restore", *command, "--dry-run")["changed"]
    assert not invoke("restore", *command, "--confirm")["committed"]
    env = dict(os.environ, PATH=os.environ["SystemRoot"]+"\\System32")
    result = subprocess.run([str(app/"spritemaster.cmd"), "version"], env=env, cwd=folder, capture_output=True)
    assert result.returncode and b"python is unavailable" in result.stderr
    print("Python candidate warning", b"Latest detected Python" in result.stderr)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="配布 確認 ") as tmp:
        check(Path(tmp), "--gui" in sys.argv)
    print("OK")
