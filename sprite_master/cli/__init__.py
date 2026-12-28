"""CLI の入力検査と CommandResult への変換。"""

import fnmatch
from itertools import chain
import json
import math

from ..core.checks import inspect
from ..core.states import group_of, states_of
from ..core.state_play import Machine
from ..core.motion import FIELDS, duration, evaluate, events, track, used
from ..core.behaviors import find
from ..core.particles import estimate, lone
import re
import sys
import traceback
from pathlib import Path

from .. import __version__
from ..application.editing import apply
from ..core.colors import VERSION
from ..core.model import Problem, color_at
from ..core.palettes import colors, palette_hash, usable
from ..core.structure import OPERATIONS
from ..application.preview import PLAYBACK, compare, played, player, query, simulate

USAGE = {
    "export": "export T --format png|sequence|sheet|elements|atlas --output PATH [--behavior NAME --seed N --time S | --from S --to S]",
    "rename": "rename T [--name NAME] [--parent DIR]",
    "duplicate": "duplicate T --to PATH",
    "backup": "backup T", "backups": "backups T",
    "restore": "restore T --id ID", "recover": "recover T --id ID",
    "pose": "pose T --animation NAME --frame F [--element ID] [--loop]",
    "events": "events T --animation NAME --from A --to B [--loop]",
    "unused": "unused T",
    "tree": "tree T [--element ID]", "order": "order T", "bounds": "bounds T",
    "get": "get T --element ID", "hit": "hit T --point X,Y",
    "create": "create T [--type composite|particle] [--name NAME] [--memo TEXT]", "compare": "compare BEFORE.png AFTER.png",
    "version": "version", "help": "help [command]", "schema": "schema TYPE",
    "list": "list [--folder PATH] [--pattern GLOB] [--type composite|particle]", "info": "info T [--full]", "validate": "validate T | validate --all [--schema-only | --references --images --animations --palettes]",
    "pixels": "pixels T --image NAME [--point X,Y | --rect X,Y,W,H] [--format rgba|indexed|text|png]",
    "render": "render T [--sheet] --output FILE [--screen WxH] (新規 PNG・基本姿勢)",
    "apply": "apply T --input FILE (共通パレット単独は T に . を指定、ExportPalette はルート内の新規 JSON)",
    "palette": "palette [NAME]", "colors": "colors T [--image NAME]",
    "import": "import T --atlas FILE | import T --image FILE [--mode pad/resize/crop] [--align center] [--dithering MODE] (PNG)",
    "capabilities": "capabilities",
    "migrate": "migrate [--dry-run] (プロジェクトフォルダ全体の旧形式 #RRGGBBAA を #AARRGGBB へ変換)",
    "work": "work begin TEXT | work end | work status (AI の作業中、画面の操作を止める)",
    "simulate": "simulate T [--behavior NAME] [--time S] [--seed N] [--loop on|off] [--emitter ID]",
    "states-run": "states-run T --group ID --to F [--set F:PARAMETER[=VALUE],...] [--state ID] [--blend N]"
                  " (VALUE は true、false、数値。Trigger は省略)",
}
PLAY_USAGE = " [--behavior NAME [--time S] [--seed N] [--loop on|off] [--emitter ID] [--origin X,Y]]"
KINDS = {"composite": "CompositeSprite", "particle": "Particle"}
# states-run で進められるフレーム数。10 分に当たる
RUN_FRAMES = 36000
COMMON = {"json", "pretty", "help", "verbose", "strict"}
OPTIONS = {
    "list": {"root", "folder", "pattern"}, "info": {"root", "full"}, "validate": {"root", "schema-only", "all", "references", "images", "animations", "palettes"},
    "pixels": {"root", "image", "point", "rect", "format", "output"},
    "render": {"root", "output", "screen", "scale", "filter", "pixel-snap", "background"},
    "apply": {"root", "input", "image", "dry-run", "expect-revision", "expect-operation-hash",
              "backup", "no-backup", "confirm"},
}
OPTIONS.update(colors={"root", "image"}, palette={"root"})
OPTIONS["import"] = (OPTIONS["apply"] - {"input"}) | {"align", "dithering", "mode"}
SCREEN = {"root", "screen", "scale", "pixel-snap"}
OPTIONS.update(tree={"root", "element"}, get={"root", "element"}, order={"root"},
               hit=SCREEN | {"point", "include-transparent"},
               bounds=SCREEN | {"filter", "mode", "opacity"},
               create=OPTIONS["apply"] - {"input", "image"},
               compare={"tolerance", "ignore-transparent-rgb", "fail-on-difference", "output",
                        "align", "size-mode", "diff-mode"})
OPTIONS["render"].update({"area", "bounds-mode", "rect", "opacity", "blend-mode", "blend-factor", "blend-color"})
OPTIONS.update(pose=SCREEN | {"element"}, events={"root", "animation", "from", "to", "loop"},
               unused={"root"})
OPTIONS["get"].update({"animation", "property"})
USAGE["get"] += " | get T --animation NAME [--element ID [--property KEY]]"
for command_name in ("pose", "order", "bounds", "hit", "render"):
    OPTIONS[command_name].update({"animation", "frame", "loop"})
    if command_name != "pose":
        USAGE[command_name] += " [--animation NAME [--frame F] [--loop]]"
OPTIONS["simulate"] = {"root", "loop"} | PLAYBACK-{"origin"}
OPTIONS["get"].update({"behavior", "emitter"})
USAGE["get"] += " | get T --behavior NAME [--emitter ID]"
OPTIONS["get"].add("group")
USAGE["get"] += " | get T --group ID"
OPTIONS["states-run"] = {"root", "group", "to", "set", "state", "blend"}
OPTIONS["list"].add("type")
OPTIONS["create"].add("type")
for command_name in ("bounds", "render"):
    OPTIONS[command_name] |= PLAYBACK
    USAGE[command_name] += PLAY_USAGE
OPTIONS["render"].update({"from", "to"})
USAGE["render"] += " [--from S --to S --step N --columns N]"
SWITCHES = COMMON | {"full", "all", "references", "images", "animations", "palettes", "loop","include-transparent", "fail-on-difference", "ignore-transparent-rgb", "dry-run", "schema-only", "backup", "no-backup", "confirm"}


COMMON.update({"offset", "limit"})
OPTIONS["render"].add("background-image")
OPTIONS["apply"].update({"before", "preview", "diff", "diff-mode", "background", "background-image",
                         "screen", "scale", "pixel-snap", "filter", "blend-mode"} | PLAYBACK)
OPTIONS.update(rename=OPTIONS["create"] | {"name", "parent"}, duplicate=OPTIONS["create"] | {"to"},
               backup={"root"}, backups={"root"}, restore=OPTIONS["create"] | {"id"},
               recover=OPTIONS["create"] | {"id"})
OPTIONS["create"] |= {"name", "memo"}
OPTIONS["migrate"] = {"root", "dry-run"}
OPTIONS["work"] = {"root"}
WRITES = ("create", "apply", "import", "rename", "duplicate", "restore", "recover", "migrate")


from ..application.exporting import PACK_FLAGS, IMAGE_FLAGS, export
OPTIONS["export"] = PACK_FLAGS | IMAGE_FLAGS | {"root", "output", "format", "dry-run", "confirm",
                                               "expect-revision", "expect-operation-hash"}
OPTIONS["import"].add("atlas")
OPTIONS["render"].update({"sheet", "columns", "step", "include-end-frame"})
SWITCHES.update({"sheet", "batch", "flat", "include-unused", "no-animations", "verify", "rebuild-manifest",
                 "include-end-frame", "with-background"})


def _help(topic, names):
    if topic and topic not in USAGE:
        raise ValueError("未対応のコマンドです")
    usage = USAGE[topic] if topic else " | ".join(USAGE)
    if topic == "schema":
        usage += "  TYPE = " + ", ".join(names)
    examples = {"tree": "tree Tree", "get": "get Tree --element Body", "create": "create NewSprite",
                "order": "order Tree", "bounds": "bounds Tree", "hit": "hit Tree --point 1,2",
                "compare": "compare before.png after.png","help": "help schema", "schema": "schema CommandResult", "info": "info Mini",
                "validate": "validate Mini", "pixels": "pixels Mini --image Dot --point 1,2",
                "render": "render Mini --screen 8x8 --output view.png",
                "apply": "apply Mini --input red.json --dry-run"}
    examples.update(duplicate="duplicate Mini --to Players/Blue --dry-run",
                    rename="rename Mini --name Blue --dry-run", backup="backup Mini", backups="backups Mini",
                    restore="restore Mini --id ID --dry-run", recover="recover Mini --id ID --dry-run",
                    pose="pose Mini --animation Walk --frame 10", unused="unused Mini",
                    events="events Mini --animation Walk --from 0 --to 60", colors="colors Mini")
    examples["work"] = 'work begin "歩く動きを作成中"'
    examples["states-run"] = "states-run Mini --group Game --set 0:Walking=true,30:Attack --to 90"
    examples["simulate"] = "simulate Effects/Campfire --behavior Pop --time 0.2"
    examples["export"] = "export Mini --format atlas --output Build/Mini --dry-run"
    return dict(usage=f"sm.bat {usage}",
                options=sorted("--" + o for o in COMMON | OPTIONS.get(topic, set())),
                examples=["sm.bat " + examples.get(topic, topic or "help") + " --json"])


def _parse(args, command):
    values = {}
    words = []
    tokens = iter(args)
    while (token := next(tokens, None)) is not None:
        if not token.startswith("-"):
            words.append(token)
            continue
        key = token.removeprefix("--")
        if (not token.startswith("--") or (key in values and key != "select")
                or key not in COMMON | OPTIONS.get(command, set())):
            raise ValueError(f"未対応または重複したオプションです {token}")
        if key == "loop":
            # 挙動では保存値を上書きするため off も指定できる。値の省略は on と同じ。
            following = next(tokens, None)
            values[key] = following != "off"
            if following not in ("on", "off", None):
                tokens = chain([following], tokens)
        elif key in SWITCHES:
            values[key] = True
        else:
            value = next(tokens, "")
            if not value or value.startswith("--"):
                raise ValueError(f"{token} の値が必要です")
            if key == "select":
                values.setdefault(key, []).append(value)
            else:
                values[key] = value
    if "backup" in values and "no-backup" in values:
        raise ValueError("バックアップ指定が重複しています")
    for key in ("expect-revision", "expect-operation-hash"):
        if key in values and not re.fullmatch("sha256:[0-9a-f]{64}", values[key]):
            raise ValueError("照合値が不正です")
    for key in ("offset", "limit"):
        if key in values and (not re.fullmatch("[0-9]+", values[key]) or int(values[key]) < int(key == "limit")):
            raise ValueError("診断範囲が不正です")
    return words[1:], values


def _kind(opts):
    kind = opts.get("type", "composite")
    if kind not in KINDS:
        raise ValueError("--type は composite か particle です")
    return KINDS[kind]


def _run_states(sprite, opts, warnings):
    """パラメータの変化を時刻の順に渡し、遷移とイベント、最後のステートを返す。"""
    if "group" not in opts or "to" not in opts:
        raise ValueError(USAGE["states-run"])
    number = r"-?\d+(?:\.\d+)?"
    end = float(opts["to"]) if re.fullmatch(r"\d+(?:\.\d+)?", opts["to"]) else -1
    if not 0 <= end <= RUN_FRAMES:
        raise ValueError(f"--to は 0 から {RUN_FRAMES} のフレームです")
    blend = opts.get("blend", "0")
    if not re.fullmatch(r"-?\d{1,3}", blend) or abs(int(blend)) > 600:
        raise ValueError("--blend は -600 から 600 の整数です")
    steps = []
    for text in opts["set"].split(",") if "set" in opts else ():
        found = re.fullmatch(rf"\s*(\d+(?:\.\d+)?):([A-Za-z0-9_-]+)(?:=(true|false|{number}))?\s*", text)
        if not found or float(found[1]) > end:
            raise ValueError(f"--set の指定が不正か、--to より後の時刻です {text}")
        value = found[3] or "true"
        steps.append((float(found[1]), found[2], value == "true" if value in ("true", "false") else float(value)))
    machine = Machine(sprite, opts["group"], opts.get("state"), int(blend))
    for frame, name, value in sorted(steps, key=lambda step: step[0]):
        if frame > machine.now:
            machine.update(frame-machine.now)
        machine.set(name, value)
    machine.update(end-machine.now)
    warnings.extend(dict(code="TRANSITION_LIMIT", message=f"フレーム {frame} のレイヤー {layer} で、遷移が上限の回数に達しました")
                    for frame, layer in machine.stopped)
    return dict(group=opts["group"], frames=machine.now, log=machine.log, parameters=machine.values,
                layers=[dict(layer=item.data["layer"], state=item.state["id"], animation=item.state["animation"],
                             frame=item.position(machine.now), blending=item.clip.rate(machine.now) < 1)
                        for item in machine.layers],
                settled=machine.settled is not None, settledFrame=machine.settled)


def _read(storage, cmd, target, opts, warnings):
    with storage.access():
        if cmd == "palette":
            catalog = storage.palettes()
            if target is None:
                return dict(palettes=list(catalog), names={k: p["name"] for k, p in catalog.items() if p.get("name")})
            if target not in catalog:
                raise Problem("PALETTE_NOT_FOUND", target)
            return dict(palette=catalog[target], paletteHash=palette_hash(catalog[target]),
                        usableColors=usable(catalog[target]))
        if cmd == "list":
            from ..adapters.workspace import safe
            folder = opts.get("folder", ".")
            if folder != ".":
                safe(storage.root, folder)
            items = [i for i in storage.list() if (folder == "." or i["path"].startswith(folder+"/"))
                     and fnmatch.fnmatchcase(i["name"], opts.get("pattern", "*"))]
            if "type" in opts:
                kind = _kind(opts)
                items = [i for i in items if i["type"] == kind]
            # 説明は長くなり得るため、一覧には含めない
            items = [{k: v for k, v in i.items() if k != "memo"} for i in items]
            return dict(items=items, count=len(items))
        if opts.get("schema-only"):
            return dict(checkedCount=storage.read(target, schema_only=True))
        sprite = storage.read(target)
    warnings.extend(dict(code=code, message=m) for code, m in inspect(sprite, unused=False))
    if not sprite.particle and (cmd == "simulate" or opts.keys() & PLAYBACK):
        raise Problem("UNSUPPORTED_TARGET", "挙動の指定はパーティクル専用です")
    if sprite.particle:
        if cmd in ("order", "hit", "pose", "events", "states-run") or "group" in opts:
            raise Problem("UNSUPPORTED_TARGET", f"{cmd} は複合スプライト専用です")
        if "emitter" in opts and cmd == "get" and "behavior" not in opts:
            raise ValueError("--behavior が必要です")
        if "animation" in opts:
            if opts.keys() & (PLAYBACK | {"from", "to"}):
                raise ValueError("--animation と挙動の指定は併用できません")
            if cmd in ("render", "bounds"):
                sprite = lone(sprite, opts["animation"])
    if cmd == "unused":
        return dict(images=sorted(sprite.images.keys()-used(sprite)))
    if cmd == "render" and opts.get("sheet"):
        from ..application.frames import images
        from ..adapters.png_io import decode
        path = Path(opts["output"])
        settings = dict(opts)
        settings["preview-sheet"] = True
        if "background-image" in opts:
            settings["_image"] = storage.read_png(opts["background-image"])
        if sprite.particle:
            settings["_player"] = player(sprite, opts)
        pixels = decode(images(sprite, "sheet", path, settings, lambda *args: None)[path.name], {}, False)
        storage.output(path, pixels)
        data = dict(width=pixels.shape[1], height=pixels.shape[0], path=str(path))
        return data | played(settings["_player"]) if sprite.particle else data
    if cmd == "render" and opts.keys() & {"columns", "step", "include-end-frame", "from", "to"}:
        raise ValueError("--sheet が必要です")
    name = opts.get("animation")
    if "property" in opts and (not name or not opts.get("element") or opts["property"] not in FIELDS):
        raise ValueError("項目指定には動作名と要素 ID が必要です")
    if cmd == "simulate":
        return simulate(sprite, opts)
    if cmd == "states-run":
        return _run_states(sprite, opts, warnings)
    if cmd == "get" and "group" in opts:
        if opts.keys() & {"element", "animation", "property", "behavior", "emitter"}:
            raise ValueError("取得対象は一つだけ指定してください")
        return dict(stateGroup=group_of(sprite, opts["group"]))
    if cmd == "get" and "behavior" in opts:
        if "element" in opts or name:
            raise ValueError("取得対象は一つだけ指定してください")
        item = find(sprite.definition["behaviors"], opts["behavior"], "BEHAVIOR_NOT_FOUND")
        if "emitter" in opts:
            return dict(emitter=find(item["emitters"], opts["emitter"], "EMITTER_NOT_FOUND"))
        return dict(behavior=item)
    if not name and not sprite.particle and (cmd in ("pose", "events") or "frame" in opts or "loop" in opts):
        raise ValueError("--animation が必要です")
    if cmd == "get" and not name and not opts.get("element"):
        raise ValueError("--element、--animation、--behavior、--group のいずれかが必要です")
    if name:
        if name not in sprite.animations:
            raise Problem("ANIMATION_NOT_FOUND", name)
        anim = sprite.animations[name]
        if cmd == "get":
            if "element" not in opts:
                return dict(animation=anim)
            row = track(anim, opts["element"])
            if not row:
                raise Problem("TRACK_NOT_FOUND", opts["element"])
            if "property" in opts:
                row = {k: v for k, v in row.items() if k in ("elementId", opts["property"])}
            return dict(track=row)

        def time_arg(key):
            t = float(opts.get(key, -1))
            if t < 0 or not math.isfinite(t):
                raise ValueError(f"--{key} は非負の時刻です")
            return t

        if cmd == "events":
            a, b = time_arg("from"), time_arg("to")
            if b < a:
                raise ValueError("イベント区間が逆順です")
            return dict(events=events(anim, a, b, opts.get("loop")))
        t = time_arg("frame") if cmd == "pose" or "frame" in opts else 0
        sprite = evaluate(sprite, name, t, opts.get("loop"))
    if sprite.readonly:
        warnings.append(dict(code=sprite.readonly, message="基本姿勢のみ読み取り可能です。編集はできません"))
    if warnings and opts.get("strict"):
        raise Problem("STRICT_WARNING", warnings[0]["message"])
    if cmd == "validate":
        if sprite.readonly:
            raise Problem(sprite.readonly, "未対応データが含まれるため全検査できません")
        return dict(checkedCount=1)
    if cmd == "info":
        palette = sprite.editor.get("palette", {})
        data = dict(name=target.split("/")[-1], path=target, type=sprite.definition["type"],
                    formatVersion=sprite.definition["formatVersion"],
                    revision=sprite.revision, elementCount=len(sprite.nodes), imageCount=len(sprite.images),
                    animationCount=len(sprite.animations), palette=palette.get("name"),
                    paletteMode=palette.get("mode", "None"))
        data |= {key: sprite.definition[field] for key, field in (("displayName", "name"), ("memo", "memo"))
                 if field in sprite.definition}
        if sprite.particle:
            data["behaviors"] = [dict(id=b["id"], duration=b["duration"], loop=b["loop"],
                                      emitterCount=len(b["emitters"]), particleEstimate=estimate(b))
                                 | {key: b[field] for key, field in (("displayName", "name"), ("memo", "memo")) if field in b}
                                 for b in sprite.definition["behaviors"]]
        if sprite.groups:
            data["stateGroups"] = [dict(id=g["id"], stateCount=len(states_of(g)))
                                   | {key: g[field] for key, field in (("displayName", "name"), ("memo", "memo")) if field in g}
                                   for g in sprite.groups]
        if opts.get("full"):
            data["particle" if sprite.particle else "composite"] = sprite.definition
            data.update(elements=list(sprite.nodes), images=sorted(sprite.images),
                        editor=sprite.editor or None,
                        animations=[dict(name=n, durationFrames=duration(a), animation=a)
                                    for n, a in sorted(sprite.animations.items())])
        return data
    if cmd == "tree":
        return dict(roots=sprite.tree(opts.get("element")))
    if cmd == "get":
        if opts["element"] not in sprite.nodes:
            raise Problem("ELEMENT_NOT_FOUND", opts["element"])
        return dict(element=sprite.nodes[opts["element"]])
    if cmd == "colors":
        name = opts.get("image")
        if name and name not in sprite.images:
            raise Problem("IMAGE_NOT_FOUND", name)
        return dict(colors=colors([sprite.images[name]] if name else sprite.images.values()))
    if cmd == "pixels":
        if opts["image"] not in sprite.images:
            raise Problem("IMAGE_NOT_FOUND", opts["image"])
        pixels = sprite.images[opts["image"]]
        if "point" in opts:
            if opts.keys() & {"rect", "format", "output"}:
                raise ValueError("点と矩形の指定は排他です")
            if not re.fullmatch(r"-?\d+,-?\d+", opts["point"]):
                raise ValueError("--point X,Y を指定してください")
            return dict(color=color_at(pixels, *map(int, opts["point"].split(","))))
        h, w = pixels.shape[:2]
        if "rect" in opts:
            x, y, rw, rh = map(int, opts["rect"].split(","))
            if min(x, y) < 0 or min(rw, rh) < 1 or x+rw > w or y+rh > h:
                raise Problem("INVALID_RANGE", "画像範囲外です")
            pixels = pixels[y:y+rh, x:x+rw]
            w, h = rw, rh
        fmt = opts.get("format", "rgba")
        if (fmt == "png") != ("output" in opts) or fmt not in ("rgba", "png", "indexed", "text"):
            raise ValueError("形式と出力先を確認してください")
        if fmt == "png":
            storage.output(opts["output"], pixels)
            return dict(width=w, height=h, path=opts["output"])
        if fmt == "rgba":
            return dict(width=w, height=h, rgba=[
                [color_at(pixels, x, y) for x in range(w)] for y in range(h)
            ])
        table = {}
        indices = [[table.setdefault(color_at(pixels, x, y), len(table)) for x in range(w)] for y in range(h)]
        if fmt == "indexed":
            return dict(width=w, height=h, colors=list(table), indices=indices)
        if len(table) > 0xD800-33:
            raise Problem("LIMIT_EXCEEDED", "色数が多いため indexed か png を使用してください")
        symbols = [chr(i+33) for i in range(len(table))]
        return dict(width=w, height=h, colors=dict(zip(symbols, table)),
                    rows=["".join(symbols[i] for i in row) for row in indices])
    return query(storage, sprite, cmd, opts)


def run(args, names, read_schema, storage_factory):
    command = next((s for s in args if not s.startswith("-")), "")
    target = data = None
    infos = []
    errors = []
    warnings = []
    status = 0
    opts = {}
    storage = None
    working = False

    def connect(opts):
        nonlocal storage, working
        storage = storage_factory(opts.get("root"))
        working = storage.touch()
        return storage

    try:
        params, opts = _parse(args, command)
        if "help" in opts and not params:
            data = _help(command, names)
            command = "help"
        elif "help" in opts:
            raise ValueError("コマンド名に続けて --help を指定してください")
        elif command == "help" and len(params) <= 1:
            data = _help(params[0] if params else "", names)
        elif command in ("version", "capabilities") and not params:
            data = dict(version=__version__, formatVersions=[1, VERSION])
            if command == "capabilities":
                data.update(commands=list(USAGE), operations=OPERATIONS,
                            features=dict(pixelEditing=True, animation=True,
                                          palette=True, spritePacking=True, particle=True))
        elif command == "schema" and len(params) == 1 and params[0] in names:
            data = {"schema": read_schema(params[0])}
        elif command == "validate":
            if len(params) != (0 if opts.get("all") else 1):
                raise ValueError(USAGE["validate"])
            if "schema-only" in opts and set(opts) & {"references", "images", "animations", "palettes"}:
                raise ValueError("検査範囲が重複しています")
            target = params[0] if params else None
            storage = connect(opts)
            data = dict(checkedCount=0)
            with storage.access():
                for item in storage.list() if not params else [dict(path=target)]:
                    path = item["path"]
                    try:
                        issues = storage.inspect(path, opts)
                        warnings.extend(dict(code=code, message=f"{path}　{msg}") for code, msg in issues)
                    except (Problem, OSError) as exc:
                        errors.append(dict(code=getattr(exc, "code", "READ_FAILED"), message=f"{path}　{exc}"))
                        status = max(status, getattr(exc, "status", 4))
                    data["checkedCount"] += 1
        elif command == "work":
            if not params or len(params) != (2 if params[0] == "begin" else 1) or params[0] not in ("begin", "end", "status"):
                raise ValueError(USAGE["work"])
            from ..adapters import work
            root = connect(opts).root
            ended = work.end(root) if params[0] == "end" else None
            if params[0] == "begin":
                work.begin(root, params[1])
            data = work.status(root) | (dict(ended=ended) if ended is not None else {})
        elif command == "migrate":
            if params:
                raise ValueError(USAGE["migrate"])
            from ..adapters.migration import migrate
            data = migrate(connect(opts), opts.get("dry-run", False))
            if data["skippedFiles"]:
                warnings.append(dict(code="MIGRATION_SKIPPED", message="読み取り専用の出力は再出力で更新してください　"
                                     + "、".join(data["skippedFiles"])))
        elif command == "compare" and len(params) == 2:
            data, diff = compare(*(storage_factory.read_png(p) for p in params), opts)
            if diff is not None:
                storage_factory.output(opts["output"], diff)
            if opts.get("fail-on-difference") and not data["identical"]:
                raise Problem("IMAGE_DIFFERENCE", "画像に差があります", 8)
        elif command in OPTIONS and (len(params) == (0 if command == "list" else 1) or (command == "palette" and not params)):
            target = params[0] if params else None
            required = {"apply": "input", "import": None if "atlas" in opts else "image", "pixels": "image", "render": "output", "hit": "point"}.get(command)
            if required and required not in opts:
                raise ValueError(f"--{required} が必要です")
            storage = connect(opts)
            if command == "export":
                def progress(phase, detail):
                    if phase == "Large":
                        print(f"注意　描画比較 {detail} 回を開始します", file=sys.stderr)
                    elif opts.get("verbose"):
                        print(phase, detail, file=sys.stderr)
                data = export(storage, target, opts, warnings, infos, progress)
            elif command == "import" and "atlas" in opts:
                from ..adapters.atlas_io import import_atlas
                if opts.keys() & {"image", "mode", "dithering", "align"}:
                    raise ValueError("--atlas と画像加工指定は排他です")
                data = import_atlas(storage, target, opts, warnings)
            elif command in ("backup", "backups", "restore", "recover"):
                from ..adapters.generations import command as generation_command
                if command in ("restore", "recover") and "id" not in opts:
                    raise ValueError("--id が必要です")
                data = generation_command(storage, target, command, opts)
            elif command in ("rename", "duplicate"):
                fields = {"to": "destination"} if command == "duplicate" else {"parent": "parentFolder", "name": "newName"}
                opts["single"] = {k: opts[k] for k in fields if k in opts}
                if not opts["single"]:
                    raise ValueError(USAGE[command])
                opts["command"] = command
                op = {"type": command.capitalize()+"Sprite"} | {fields[k]: v for k, v in opts["single"].items()}
                raw = json.dumps(dict(type="Operations", formatVersion=VERSION, operations=[op])).encode()
                data = apply(storage, target, raw, opts, warnings=warnings)
            elif command == "create":
                op = dict(type="CreateSprite") | (dict(kind="Particle") if _kind(opts) == "Particle" else {})
                op |= {k: opts[k] for k in ("name", "memo") if k in opts}
                raw = json.dumps(dict(type="Operations", formatVersion=VERSION, operations=[op])).encode()
                data = apply(storage, target, raw, opts, create=True)
            elif command == "import":
                def option(key, values):
                    choices = {v.lower(): v for v in values.split()}
                    return choices.get(opts.get(key, "").lower(), opts.get(key, values.split()[0]))

                mode = option("mode", "Pad Resize Crop")
                align = option("align", "Center TopLeft TopCenter TopRight CenterLeft CenterRight BottomLeft BottomCenter BottomRight")
                dither = option("dithering", "None Bayer2x2 Bayer4x4 Bayer8x8 FloydSteinberg")
                path = opts["image"]
                op = dict(type="ImportImage", image=Path(path).stem, source=path,
                          mode=mode, align=align, dithering=dither)
                opts["single"] = dict(image=path, mode=mode, align=align, dithering=dither)
                raw = json.dumps(dict(type="Operations", formatVersion=VERSION, operations=[op])).encode()
                data = apply(storage, target, raw, opts, warnings=warnings)
            elif command == "apply":
                source = opts["input"]
                raw = sys.stdin.buffer.read() if source == "-" else Path(source).read_bytes()
                data = apply(storage, target, raw, opts, warnings=warnings)
            else:
                data = _read(storage, command, target, opts, warnings)
        else:
            raise ValueError("コマンドまたは引数が不正です。help で使用方法を確認してください。")
        if not errors and warnings and opts.get("strict"):
            raise Problem("STRICT_WARNING", warnings[0]["message"])
    except Problem as exc:
        status = exc.status
        if command in WRITES:
            data = getattr(exc, "details", {})
            if hasattr(exc, "index"):
                data["failedOperationIndex"] = exc.index
        diagnostic = dict(code=exc.code, message=str(exc))
        if exc.code == "SESSION_LOCKED" and "work begin" not in str(exc) and command != "work":
            diagnostic["message"] += "。画面を閉じるか、利用者に確かめてから work begin を実行してください"
        if hasattr(exc, "value"):
            diagnostic["value"] = exc.value
        if status == 8 and command == "export":
            data = exc.details
        errors.append(diagnostic)
    except KeyboardInterrupt:
        if command != "export":
            raise
        status = 130
        errors.append(dict(code="EXPORT_CANCELLED", message="出力を中止しました"))
    except ValueError as exc:
        status = 2
        errors.append(dict(code="INVALID_ARGUMENT", message=str(exc)))
    except OSError as exc:
        status = 4
        errors.append(dict(code="READ_FAILED", message=str(exc) or "入出力に失敗しました"))
    except Exception:
        status = 1
        traceback.print_exc(file=sys.stderr)
        errors.append(dict(code="INTERNAL_ERROR", message="内部エラーが発生しました"))
    if storage and working:
        # 時間のかかる処理の終わりも、AI が動いている記録に含める
        storage.touch(revive=True)
    if errors and command in WRITES:
        data = dict(committed=False, dryRun="--dry-run" in args) | (data or {})
    result = dict(success=status == 0, exitCode=status, command=command, target=target,
                  data=data, warnings=warnings, errors=errors)
    if infos:
        result["infos"] = infos
    if "limit" in opts or "offset" in opts:
        start = int(opts.get("offset", 0))
        total = len(errors)+len(warnings)+len(infos)
        stop = start+int(opts.get("limit", total))
        cut = len(errors)
        result["errors"] = errors[start:stop]
        result["warnings"] = warnings[max(0, start-cut):max(0, stop-cut)]
        end = cut+len(warnings)
        if infos:
            result["infos"] = infos[max(0, start-end):max(0, stop-end)]
        count = len(result["errors"])+len(result["warnings"])+len(result.get("infos", []))
        if errors and not result["errors"]:
            result["errors"] = errors[:1]
        result["page"] = dict(totalCount=total, returnedCount=count, truncated=count < total)
    if "--verbose" in args:
        print(f"command={command!r} exitCode={status}", file=sys.stderr)
    if "--json" in args or "--pretty" in args:
        text = json.dumps(result, ensure_ascii=False, allow_nan=False,
                          indent="\t" if "--pretty" in args else None)
        sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    elif errors:
        print(errors[0]["message"], file=sys.stderr)
    elif command == "version":
        print(f"SpriteMaster {__version__} (JSON v{VERSION})")
    elif command == "help":
        print(data["usage"], *data["options"])
        print(*data["examples"])
    else:
        print(json.dumps(data.get("schema", data), ensure_ascii=False, indent="\t"))
    if not ("--json" in args or "--pretty" in args):
        for warning in warnings:
            print(warning["message"], file=sys.stderr)
    return status
