"""開発用の確認 ZIP を許可したファイルだけから再現可能な形で生成する。"""

from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[2]


def inputs():
    for name in ("spritemaster.py", "spritemaster_gui.py", "spritemaster.cmd", "spritemaster_gui.cmd",
                 "spritemaster_gui.bat", "setup.bat", "tools/setup_env.py", "README.md", "LICENSE.txt", "LICENSE.ja.txt",
                 "requirements.txt", "requirements-gui.txt", "sprite_master/gui/sprite_master.png", "sprite_master/gui/check.png", *(f"sprite_master/gui/{image}_{theme}.png" for image in ("up", "down", "close") for theme in ("light", "dark")), "documents/UserGuide.md",
                 "documents/Specification.md", "documents/GuiLayout.pdf", "documents/GuiDesign.md",
                 "documents/AiCommands.md", "documents/ParticleSpecification.md", "documents/Easing.md", "documents/JsonFormat.md"):
        yield name, ROOT/name
    for path in (ROOT/"sprite_master").rglob("*.py"):
        yield path.relative_to(ROOT).as_posix(), path
    for folder in ("Manual", "ReleaseNote"):
        for path in (ROOT/folder).rglob("*.*"):
            yield path.relative_to(ROOT).as_posix(), path
    for path in (ROOT/"documents/Schemas").glob("*.schema.json"):
        yield path.relative_to(ROOT).as_posix(), path
    for name in ["Standard.sm.json", "Character/Character.json", "Character/Editor.json", "Palettes/Lumen.json",
                 *(f"Character/Elements/{k}.png" for k in ("Arm", "Blink", "Body", "Eye", "Hand", "Head", "Leg", "Mouth")),
                 *(f"Character/Animations/{k}.json" for k in ("Idle", "Walk", "Jump", "Attack"))]:
        yield "Samples/Standard/"+name, ROOT/"Samples/Standard"/name
    for sample in ("Campfire", "Sparks"):
        folder = ROOT/"Samples/Standard/Effects"/sample
        for path in (folder/(sample+".json"), *folder.glob("Elements/*.png"), *folder.glob("Animations/*.json")):
            yield path.relative_to(ROOT).as_posix(), path
    for sample in ("Tree", "Pair"):
        folder = ROOT/"ai_temporary/tests/Reference"/sample
        yield f"Samples/Standard/{sample}/{sample}.json", folder/(sample+".json")
        for path in (folder/"Elements").glob("*.png"):
            yield f"Samples/Standard/{sample}/Elements/{path.name}", path


def build():
    files = {}
    for name, source in sorted(inputs()):
        if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
            raise ValueError(name)
        data = source.read_bytes()
        if source.suffix in (".py", ".json", ".md", ".cmd", ".txt", ".html", ".css"):
            data = data.replace(b"\r\n", b"\n")
        files[name] = data
    files["SHA256SUMS.txt"] = "".join(f"{sha256(raw).hexdigest()}  {key}\n"
                                     for key, raw in files.items()).encode()
    dest = ROOT/"ai_temporary/p7/SpriteMaster-candidate.zip"
    dest.parent.mkdir(exist_ok=True)
    with ZipFile(dest, "w") as archive:
        for name, data in files.items():
            archive.writestr(ZipInfo("SpriteMaster/"+name), data, compress_type=ZIP_DEFLATED)
    print(dest.name, len(files), sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    build()
