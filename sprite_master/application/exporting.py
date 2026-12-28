"""単体・一括共通の出力計画。対象と保存元を確定してから成果物を反映する。"""

from dataclasses import replace
from pathlib import Path

from ..adapters import workspace as ws, delivery, atlas_io
from ..adapters.generations import encode, own
from ..adapters.png_io import encode as png
from ..adapters.transactions import content, fingerprint
from ..core.model import Problem
from ..core.motion import used
from ..core.atlas import pack
from . import frames, verification
from .preview import PLAYBACK, played, player

PACK = {"elements", "atlas"}
SIZES = {"multiple-of-8": "MultipleOf8", "power-of-two": "PowerOfTwo"}
PACK_FLAGS = set("batch select flat include-unused animations no-animations atlas-size-mode verify verify-mode rebuild-manifest".split())
IMAGE_FLAGS = set("step columns include-end-frame loop frame animation screen scale pixel-snap filter area bounds-mode rect opacity blend-mode blend-factor blend-color background with-background from to".split()) | PLAYBACK


def validate(opts):
    fmt = opts.get("format")
    if fmt not in PACK | {"png", "sheet", "sequence"} or not opts.get("output"):
        raise ValueError("--format と --output を確認してください")
    if opts.keys() & (IMAGE_FLAGS if fmt in PACK else PACK_FLAGS):
        raise ValueError("出力形式と引数が一致しません")
    if ("atlas-size-mode" in opts and (fmt != "atlas" or opts["atlas-size-mode"] not in SIZES)
            or "verify-mode" in opts and (not opts.get("verify") or opts["verify-mode"] not in verification.MODES)
            or opts.get("rebuild-manifest") and (opts.get("batch") or opts.get("verify"))
            or not opts.get("batch") and opts.keys() & {"flat", "select"}):
        raise ValueError("出力オプションを確認してください")
    if "animations" in opts:
        names = opts["animations"].split(",")
        if opts.get("no-animations") or not all(names) or len(names) != len(set(names)):
            raise ValueError("アニメーション指定が不正です")
        return set(names)
    if fmt in PACK:
        return set() if opts.get("no-animations") else None
    return {opts["animation"]} if opts.get("animation") else set()


def destinations(root, target, opts):
    fmt = opts["format"]
    dest = delivery.absolute(opts["output"])
    if dest.is_relative_to(root/".SpriteMaster") or dest.is_relative_to(root/"Palettes"):
        raise Problem("INVALID_OUTPUT", str(dest))
    sources = {i["path"] for i in ws.discover(root)}
    if opts.get("batch"):
        folder = root if target == "." else ws.safe(root, target)
        choices = {ws.safe(root, name).relative_to(folder).as_posix(): name for name in sources
                   if ws.safe(root, name).is_relative_to(folder) and root/name != folder}
        selected = opts.get("select", list(choices))
        if not selected or len(set(selected)) != len(selected) or set(selected)-choices.keys():
            raise Problem("INVALID_SELECTION", target)
        paths = {choices[k]: dest/(Path(k).name if opts.get("flat") else k) for k in selected}
    else:
        if target not in sources:
            raise Problem("SPRITE_NOT_FOUND", target)
        if fmt in PACK and dest.name != Path(target).name:
            raise Problem("INVALID_OUTPUT", "出力フォルダ名は制作対象の名前と一致させてください")
        if fmt in ("png", "sheet") and dest.suffix != ".png":
            raise ValueError("PNG ファイルを指定してください")
        paths = {target: dest if fmt in PACK or fmt == "sequence" else dest.parent}
    if opts.get("rebuild-manifest") and dest != root/target:
        sources = {s for s in sources if root/s != dest}
    seen = set()
    for out in paths.values():
        delivery.absolute(out)
        if (any(p.is_relative_to(out) or out.is_relative_to(p) for p in seen)
                or any(out.is_relative_to(root/s) or (fmt in PACK and (root/s).is_relative_to(out)) for s in sources)
                or fmt in PACK and root.is_relative_to(out)):
            raise Problem("OUTPUT_CONFLICT", str(out))
        seen.add(out)
    return dict(sorted(paths.items()))


def package(src, files, opts, warnings, progress):
    name = Path(src.target).name
    result = {p: ws.upgraded(raw, "Animation") for p, raw in own(files, src.target).items()
              if p.startswith("Animations/")}
    states = ws.states_path(src.target)
    if states in files:
        result[ws.STATES] = files[states]
    selected = set(src.images) if opts.get("include-unused") else used(src)
    src = replace(src, images={k: v for k, v in src.images.items() if k in selected})
    for key, img in src.images.items():
        if not img[..., 3].any():
            warnings.append(dict(code="TRANSPARENT_IMAGE", message=f"{src.target}/{key}.png は全画素が透明です"))
    definition = src.definition.copy()
    if opts["format"] == "atlas":
        mode = SIZES.get(opts.get("atlas-size-mode"), src.project.get("atlasSizeMode", "MultipleOf8"))
        pixels, table = pack(src.target, src.images, src.project, mode, warnings, progress)
        definition.update(atlas_image=name+"_Atlas", atlas_rects=name+"_Atlas")
        result[name+"_Atlas.png"] = png(pixels)
        result[name+"_Atlas.json"] = encode(table)
    else:
        for key in sorted(src.images):
            p = "Elements/"+key+".png"
            result[p] = files[src.target+"/"+p]
    result[name+".json"] = encode(definition)
    planned = atlas_io.parse(src.target, result, src.project, warnings)
    return result, (src, planned)


def conflict(path):
    return Problem("EXTERNAL_MODIFICATION", str(path), 6)


def diff(root, source, out, files, opts, report, observed):
    managed = opts["format"] in PACK
    rebuild = opts.get("rebuild-manifest")
    manifest = delivery.manifest(root, out)
    prior = content(manifest) if managed else None
    old = {}
    if managed:
        observed[manifest] = fingerprint(prior)
    if prior is not None:
        try:
            obj = ws.checked(prior, "ExportManifest")
            registered = delivery.managed_files(prior, out)
        except Problem as exc:
            raise Problem("INVALID_MANIFEST", str(manifest)) from exc
        if obj["output"] != delivery.normalized(out):
            raise conflict(manifest)
        if rebuild:
            if source == obj["source"] or ws.safe(root, obj["source"]).exists():
                raise conflict(manifest)
        elif obj["source"] != source:
            raise conflict(manifest)
        else:
            old = registered
    changes = {}
    entries = []
    for key in sorted(files.keys() | old.keys()):
        path = ws.safe(out, key)
        before = observed[path] = fingerprint(content(path))
        data = files.get(key)
        after = fingerprint(data)
        label = str(path)
        if rebuild:
            if before != after:
                report["missingFiles" if before is None else "mismatchedFiles"].append(key)
                continue
            report["files"].append(key)
        else:
            if before is not None and (not managed or old.get(key) != before):
                raise conflict(path)
            if after:
                report["files"].append(label)
            if before != after:
                changes[key] = before, data
                kind = "removedFiles" if not after else "createdFiles" if not before else "replacedFiles"
                report[kind].append(label)
            elif after:
                report["unchangedFiles"].append(label)
        if after:
            entries.append(dict(path=key, hash=after))
    if managed:
        if rebuild:
            report["unmanagedFiles"] = sorted(p.relative_to(out).as_posix() for p in out.rglob("*")
                                              if p.is_file() and p.relative_to(out).as_posix() not in files)
            if any("/" not in p and p not in report["files"] and (p != ws.STATES or ws.states_path(source) is None) for p in files):
                raise Problem("INVALID_MANIFEST", "必須ファイルが一致しません")
        raw = encode(dict(type="ExportManifest", formatVersion=1, source=source, output=delivery.normalized(out),
                          format=opts["format"].capitalize(), files=entries))
        ws.checked(raw, "ExportManifest")
        if raw != prior:
            changes["@manifest"] = fingerprint(prior), raw
    return changes


def gather(root, target, selected, fmt):
    """出力に使うファイル。挙動は全アニメーションを必要とするため、除外の指定は参照を調べてから適用する。"""
    files = ws.inventory(root, target, selected)
    data = ws.definition(files[f"{target}/{Path(target).name}.json"])
    if data["type"] != "Particle":
        return files, selected
    if fmt not in PACK:
        return ws.inventory(root, target), None
    missing = [f"{b['id']}/{e['id']}: {e['animation']['name']}" for b in data["behaviors"] for e in b["emitters"]
               if selected is not None and e["animation"] and e["animation"]["name"] not in selected]
    if missing:
        raise Problem("ANIMATION_IN_USE", "挙動が使うアニメーションは除外できません " + "、".join(missing))
    return files, selected


def export(store, target, opts, warnings, infos, progress=lambda *args: None, owned=False):
    selected = validate(opts)
    root, fmt = store.root, opts["format"]
    dry = opts.get("dry-run", False)
    rebuild = opts.get("rebuild-manifest")
    report = dict(files=[])
    for key in (("missingFiles", "mismatchedFiles", "unmanagedFiles") if rebuild else
                ("createdFiles", "replacedFiles", "unchangedFiles", "removedFiles")):
        report[key] = []
    with store.access(write=not dry, owned=owned):
        paths = destinations(root, target, opts)
        if opts.get("batch"):
            report["targets"] = list(paths)
        with delivery.locked(paths.values()):
            sources, observed, groups, pairs, chosen = {}, {}, {}, [], {}
            for src, out in paths.items():
                progress("Inspect", src)
                files, chosen[src] = gather(root, src, selected, fmt)
                sources[src] = ws.revision(files)
                doc = ws.from_files(files, src)
                if selected and selected-doc.animations.keys():
                    raise Problem("ANIMATION_NOT_FOUND", src)
                if fmt in PACK:
                    planned, pair = package(doc, files, opts, warnings, progress)
                    if opts.get("verify"):
                        pairs.append(pair)
                else:
                    settings = dict(opts)
                    if doc.particle and "animation" not in opts:
                        # 毎回異なる乱数でも、同じ出力を作り直せるように使った値を返す。
                        play = player(doc, opts)
                        settings["_player"] = play
                        report.update(played(play))
                    planned = frames.images(doc, fmt, Path(opts["output"]), settings, progress)
                groups[out] = diff(root, src, out, planned, opts, report, observed)
            if opts.get("strict") and warnings:
                raise Problem("STRICT_WARNING", warnings[0]["message"])
            fields = {k: v for k, v in sorted(opts.items()) if k in PACK_FLAGS | IMAGE_FLAGS | {"format"}}
            rev = ws.digest(encode(sources), encode({str(k): v for k, v in sorted(observed.items())}))
            op = ws.digest("export", target, delivery.normalized(opts["output"]), encode(fields))
            if opts.get("expect-revision", rev) != rev or opts.get("expect-operation-hash", op) != op:
                raise conflict(target)
            report.update(revision=rev, operationHash=op)
            if pairs:
                verification.verify(pairs, opts.get("verify-mode", "standard"), report, progress, infos)
            if dry:
                return report
            if (rebuild or report.get("replacedFiles") or report.get("removedFiles")) and not opts.get("confirm"):
                raise Problem("CONFIRMATION_REQUIRED", "置換・削除・管理登録には確認が必要です", 7)

            def guard():
                try:
                    if destinations(root, target, opts) != paths:
                        raise conflict(target)
                    for name, revision in sources.items():
                        if ws.revision(ws.inventory(root, name, chosen[name])) != revision:
                            raise conflict(name)
                except Problem as exc:
                    raise conflict(target) from exc
                for path, digest in observed.items():
                    if fingerprint(content(delivery.absolute(path))) != digest:
                        raise conflict(path)

            delivery.commit(root, groups, guard, fmt not in PACK, progress)
            if fmt == "elements" and not rebuild:
                for dest in groups:
                    ws.safe(dest, "Elements").mkdir(exist_ok=True)
    return report
