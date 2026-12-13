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


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("kit", "player", "dev", "hud"):
        p.add_argument(arg, type=Path)
    p.add_argument("--light", choices=("day", "night"), required=True)
    p.add_argument("--plan", type=Path, nargs=3, metavar=("MESH", "LAND", "SUB"))
    p.add_argument("--clip", type=Path, help="raw movie with a sibling .log")
    a = p.parse_args(argv)
    if bool(a.plan) == bool(a.clip):
        p.error("Supply either --plan MESH LAND SUB or --clip MOVIE")
    try:
        kit = a.kit.resolve(strict=True)
        desired = sources(kit / "look", kit / f"look/{a.light}.bin",
                          kit / f"motion/{a.light}.sub", kit / "moves")
        actual = sources(*(a.plan or recorded(a.clip)), a.dev)
        hashes = {}

        def digest(path):
            key = require_file(path).resolve(strict=True)
            if key not in hashes:
                with key.open("rb") as stream:
                    hashes[key] = hashlib.file_digest(stream, "sha256").hexdigest()
            return hashes[key]

        observed = {name: digest(path) for name, path in actual.items()}
        changed = [name for name in observed if observed[name] != digest(desired[name])]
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
