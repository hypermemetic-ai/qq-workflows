#!/usr/bin/env python3
"""Compare a planned or recorded v13 capture with a moving fit and gold HUD."""

import argparse
import hashlib
import json
import mmap
from pathlib import Path
import re
import sys


def require_file(path):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"Missing or empty file: {path}")
    return path


def recorded(clip):
    log = clip.with_suffix(".log").read_text(encoding="utf8")

    def one(pattern):
        matches = re.findall("^" + pattern + "$", log, re.M)
        if len(matches) != 1 or not Path(matches[0]).is_absolute():
            raise ValueError(f"{clip}: expected one absolute path for {pattern}")
        return Path(matches[0])

    video = one(r"video: [1-9]\d* pictures to (.+) \([^)]+\)")
    if not require_file(clip).samefile(video):
        raise ValueError(f"Log names a different clip: {video}")
    return (one(r"private guard\.cast \S+ on (.+)"),
            one(r"pass draws [1-9]\d* triangles from (.+)"),
            one(r"perf: THREE_SEN_PERF_SUB: [1-9]\d* substitutions from (.+)"))


def sources(mesh, land, sub, dev):
    files = {name: mesh / name for name in
             ("fighter.mesh", "guard.cast", "fall.dat", "reach.dat", "digit-mask.bin",
              "folds_bent.tex", "folds_rest.tex")}
    files.update(light=land, motion=sub, guard=dev / "assets/fighter/poses/guard.json")
    return files


def capture_settings(path, digest, *, clip=None, player=None, dev=None, inputs=None):
    """Read a saved capture receipt without executing its command."""
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError(f"{path}: duplicate receipt key")
        return result

    recipe = json.loads(require_file(path).read_text(encoding="utf8"), object_pairs_hook=unique)
    if not isinstance(recipe, dict):
        raise ValueError(f"{path}: expected a capture receipt")
    cmd, env, sha = (recipe.get(k) for k in ("cmd", "env", "sha"))
    if (not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x for x in cmd)
            or not isinstance(sha, dict) or not isinstance(env, dict)
            or not all(isinstance(x, str) for x in env.values())):
        raise ValueError(f"{path}: expected cmd, env and sha")

    def argument(flag):
        if cmd.count(flag) != 1 or cmd[-1] == flag:
            raise ValueError(f"{path}: expected one {flag}")
        return cmd[cmd.index(flag) + 1]

    root = Path(argument("--dev"))
    mesh = Path(argument("--mesh"))
    files = {"player": Path(cmd[0]), "replay": Path(argument("--replay")),
             "guard": root / "assets/fighter/poses/guard.json", "rules": root / "assets/rules/rules.txt",
             "mesh": mesh / "fighter.mesh", "land": Path(env.get("JU_LAND", "")),
             "motion": Path(env.get("THREE_SEN_PERF_SUB", ""))}
    if not env.get("THREE_SEN_STAGE"):
        raise ValueError(f"{path}: missing stage")
    settings = {k: v for k, v in env.items() if k.startswith(("JU_", "THREE_SEN_"))
                and k not in ("JU_FIT_TRACE", "JU_LAND", "THREE_SEN_CAM_LOG",
                              "THREE_SEN_DEV_SOCKET", "THREE_SEN_PERF_SUB")}
    for name, source in files.items():
        saved = sha.get(str(source))
        if not source.is_absolute() or not isinstance(saved, str) or not re.fullmatch("[0-9a-f]{64}", saved):
            raise ValueError(f"{path}: missing recorded digest for {name}")
        settings[name] = saved
    if clip is not None:
        actual = [Path(argument("--video")), files["player"], root, mesh, files["land"], files["motion"]]
        if not all(p.is_absolute() and p.samefile(q) for p, q in zip(actual, [clip, player, dev, *inputs])):
            raise ValueError(f"{path}: receipt does not match the clip, player or loaded sources")
        for name, source in files.items():
            if digest(source) != settings[name]:
                raise ValueError(f"{path}: {name} changed since capture")
    return settings


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("kit", "player", "dev", "hud"):
        p.add_argument(arg, type=Path)
    p.add_argument("--light", choices=("day", "night"), required=True)
    p.add_argument("--plan", type=Path, nargs=3, metavar=("MESH", "LAND", "SUB"))
    p.add_argument("--clip", type=Path, help="raw movie with a sibling .log")
    p.add_argument("--match", type=Path, help="compare the clip's .command with the approved capture receipt")
    a = p.parse_args(argv)
    if bool(a.plan) == bool(a.clip):
        p.error("Supply either --plan MESH LAND SUB or --clip MOVIE")
    if a.match and not a.clip:
        p.error("--match requires a recorded clip")
    try:
        kit = a.kit.resolve(strict=True)
        desired = sources(kit / "look", kit / f"look/{a.light}.bin",
                          kit / f"motion/{a.light}.sub", kit / "moves")
        inputs = a.plan or recorded(a.clip)
        actual = sources(*inputs, a.dev)
        hashes = {}

        def digest(path):
            key = require_file(path).resolve(strict=True)
            if key not in hashes:
                with key.open("rb") as stream:
                    hashes[key] = hashlib.file_digest(stream, "sha256").hexdigest()
            return hashes[key]

        observed = {name: digest(path) for name, path in actual.items()}
        changed = [name for name in observed if observed[name] != digest(desired[name])]
        if a.match:
            expected = capture_settings(a.match, digest)
            played = capture_settings(a.clip.with_suffix(".command"), digest, clip=a.clip,
                                      player=a.player, dev=a.dev, inputs=inputs)
            changed.extend(f"capture {k}" for k in sorted(expected.keys() | played.keys())
                           if expected.get(k) != played.get(k))
        shader = require_file(a.hud).read_bytes()
        with require_file(a.player).open("rb") as player:
            with mmap.mmap(player.fileno(), 0, access=mmap.ACCESS_READ) as binary:
                if binary.find(shader) < 0:
                    changed.append("HUD source absent from player")
        print(json.dumps(dict(kit=str(kit), light=a.light, player=digest(a.player),
                              hud=digest(a.hud), observed=observed, differences=changed),
                         sort_keys=True))
        return 3 if changed else 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Cannot verify preview sources: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
