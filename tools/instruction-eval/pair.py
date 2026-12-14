"""Prepare and check prospective blind comparisons of supplied captures. No inference."""

import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile

if __name__ == "__main__":  # Allow the sibling import under python -I.
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from replay import Invalid, SIDES, fields, nonblank, parse, require, unique_object


def encode(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode() + b"\n"


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique_object)


def write(path, data, *, editable=False):
    mode = 0o600 if editable else 0o400
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode), "wb") as f:
        f.write(encode(data))


def validate(plan):
    fields(plan, ("variants", "cases", "repeats"), "plan")
    require(type(plan["repeats"]) is int and plan["repeats"] > 0, "need positive integer repeats")
    require(isinstance(plan["cases"], list), "need a case list")
    # Let replay own the shared schema. No actual outputs are allowed at freeze.
    cases, splits = [], {}
    for case in plan["cases"]:
        fields(case, ("id", "job", "role", "split", "source", "expected", "input", "family"), "case")
        require(nonblank(case["input"]), "need the exact task input")
        require(nonblank(case["family"]), "need a case family")
        for key in (("family", case["family"].strip().casefold()), ("task", input_hash(case))):
            require(splits.setdefault(key, case["split"]) == case["split"],
                    "same family or task in development and holdout")
        row = case.copy()
        del row["input"]
        del row["family"]
        for side in SIDES:
            row[side] = {"output": "-", "observed": case["expected"], "evidence": "-"}
        cases.append(row)
    variants = plan["variants"]
    parse(encode({"variants": variants, "cases": cases}))


def token(key, value):
    return hmac.digest(key, json.dumps(value, sort_keys=True).encode(), "sha256").hex()


def input_hash(case):
    return hashlib.sha256(case["input"].encode()).hexdigest()


def requests(plan, key, digest):
    for repeat in range(1, plan["repeats"] + 1):
        for case in plan["cases"]:
            for side in SIDES:
                cell = (repeat, case["id"], side)
                yield cell, {"request": token(key, [digest, cell]), "repeat": repeat,
                             **plan["variants"][side], "input": case["input"],
                             "inputSha256": None, "capture": None, "output": None}


def freeze(plan, root):
    validate(plan)
    key = secrets.token_bytes(32)
    digest = hashlib.sha256(encode(plan)).hexdigest()
    root.mkdir(mode=0o700)
    write(root / "manifest.json", plan)
    write(root / "seal.json", {"sha256": digest, "key": key.hex()})
    write(root / "captures.json", [row for _, row in requests(plan, key, digest)], editable=True)
    return digest


def index(rows, name, count):
    require(isinstance(rows, list) and len(rows) == count, f"wrong number of {name} rows")
    result = {}
    for row in rows:
        require(isinstance(row, dict) and nonblank(row.get(name)) and row[name] not in result,
                f"missing or duplicate {name}")
        result[row[name]] = row
    return result


def match(root):
    require(root.is_dir() and not root.is_symlink() and not root.stat().st_mode & 0o077,
            "need a private trial directory")
    raw = (root / "manifest.json").read_bytes()
    seal = read(root / "seal.json")
    fields(seal, ("sha256", "key"), "seal")
    digest = hashlib.sha256(raw).hexdigest()
    require(digest == seal["sha256"], "frozen manifest changed")
    key = bytes.fromhex(seal["key"])
    require(len(key) == 32, "invalid trial key")
    plan = json.loads(raw, object_pairs_hook=unique_object)
    validate(plan)
    count = len(plan["cases"]) * len(SIDES) * plan["repeats"]
    captures = index(read(root / "captures.json"), "request", count)
    seen = set()
    cells = {}
    for cell, request in requests(plan, key, digest):
        found = captures.get(request["request"])
        fields(found, request, "capture")
        ref = found["capture"]
        require(nonblank(ref) and ref.strip() not in seen, "missing or duplicate capture reference")
        seen.add(ref.strip())
        require(nonblank(found["output"]), "missing output")
        request.update(capture=ref, output=found["output"], inputSha256=input_hash(request))
        require(type(found["repeat"]) is int and found == request, "capture does not match request")
        # Commit to the full capture, independently of file order or JSON formatting.
        cells[cell] = (token(key, found), found)
    return plan, digest, cells


def blind(root):
    plan, _, cells = match(root)
    packet = []
    for repeat in range(1, plan["repeats"] + 1):
        for case in plan["cases"]:
            for side in SIDES:
                opaque, capture = cells[repeat, case["id"], side]
                packet.append({"id": opaque, "input": case["input"], "output": capture["output"],
                               "observed": dict.fromkeys(sorted(case["expected"])), "evidence": None})
    secrets.SystemRandom().shuffle(packet)
    write(root / "packet.json", packet, editable=True)


def export(root):
    plan, digest, cells = match(root)
    judged = index(read(root / "packet.json"), "id", len(cells))
    files = []
    for repeat in range(1, plan["repeats"] + 1):
        cases = []
        for case in plan["cases"]:
            row = case.copy()
            del row["input"]
            source = {"source": case["source"], "family": row.pop("family"),
                      "manifestSha256": digest, "repeat": repeat,
                      "inputSha256": input_hash(case)}
            for side in SIDES:
                opaque, capture = cells[repeat, case["id"], side]
                judgment = judged.get(opaque)
                fields(judgment, ("id", "input", "output", "observed", "evidence"), "judgment")
                require(judgment["input"] == case["input"] and judgment["output"] == capture["output"],
                        "judgment does not match task and reply")
                source[side] = {"capture": capture["capture"], "id": opaque}
                row[side] = {k: judgment[k] for k in ("output", "observed", "evidence")}
            row["source"] = json.dumps(source)
            cases.append(row)
        files.append(parse(encode({"variants": plan["variants"], "cases": cases})))
    # Expose a complete set in one rename. A failed retry cannot mix two runs.
    destination = root / "exported"
    if os.path.lexists(destination) or any(root.glob("paired-*.json")):
        raise FileExistsError
    with tempfile.TemporaryDirectory(dir=root) as staging:
        for repeat, paired in enumerate(files, 1):
            write(Path(staging) / f"paired-{repeat}.json", paired)
        Path(staging).rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("freeze", "blind", "export"):
        sub = commands.add_parser(command)
        if command == "freeze":
            sub.add_argument("manifest", type=Path)
        sub.add_argument("trial", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "freeze":
            print(freeze(read(args.manifest), args.trial))
        elif args.command == "blind":
            blind(args.trial)
        else:
            export(args.trial)
    except Invalid as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        sys.exit("Check private trial files and JSON. Existing files cannot be overwritten.")
