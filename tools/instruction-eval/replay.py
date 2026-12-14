"""Compare supplied labels for paired saved replies in an offline Promptfoo replay."""

import argparse
from base64 import b64encode
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


CLI = Path(os.environ.get("PROMPTFOO_BIN",
                         Path.home() / "tmp/studies/review-evals/node_modules/.bin/promptfoo"))
SIDES = ("baseline", "candidate")


class Invalid(Exception):
    """Safe to print. Never include user data in diagnostics."""


def require(condition, message):
    if not condition:
        raise Invalid(message)


def unique_object(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def fields(obj, names, where):
    require(isinstance(obj, dict) and obj.keys() == set(names),
            f"{where} has missing or unexpected fields")


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def parse(raw):
    data = json.loads(raw, object_pairs_hook=unique_object)
    fields(data, ("variants", "cases"), "input")
    fields(data["variants"], SIDES, "variants")
    for side, variant in data["variants"].items():
        fields(variant, ("model", "promptHash"), side)
        require(nonblank(variant["model"]) and variant["model"] == variant["model"].strip(),
                f"{side} needs a trimmed model name")
        digest = variant["promptHash"]
        require(isinstance(digest, str) and re.fullmatch("[a-f0-9]{64}", digest),
                f"{side} needs a lowercase SHA-256 promptHash")
    before, after = (data["variants"][s] for s in SIDES)
    require((before["model"] == after["model"]) != (before["promptHash"] == after["promptHash"]),
            "compare prompts on one model or models on one prompt")

    cases = data["cases"]
    require(isinstance(cases, list) and cases, "need at least one paired case")
    ids = set()
    for index, case in enumerate(cases):
        where = f"cases[{index}]"
        fields(case, ("id", "job", "role", "split", "source", "expected", *SIDES), where)
        for key in ("id", "job", "role", "source"):
            require(nonblank(case[key]), f"{where} needs {key}")
        require(case["id"].strip() not in ids, f"{where} repeats a case ID")
        ids.add(case["id"].strip())
        require(case["split"] in ("dev", "holdout"), f"{where} needs dev or holdout")
        axes = case["expected"]
        require(isinstance(axes, dict) and axes and
                all(nonblank(k) and type(v) is bool for k, v in axes.items()),
                f"{where} needs named boolean expectations")
        for side in SIDES:
            cell = case[side]
            fields(cell, ("output", "observed", "evidence"), f"{where}.{side}")
            for key in ("output", "evidence"):
                require(nonblank(cell[key]), f"{where}.{side} needs {key}")
            fields(cell["observed"], axes, f"{where}.{side}.observed")
            require(all(type(v) is bool for v in cell["observed"].values()),
                    f"{where}.{side} needs boolean observations")
    return data


def make_tests(cases):
    tests = []
    for case in cases:
        for side in SIDES:
            cell = case[side]
            # Opaque literal frame. Even identical replies, file:// and templates are safe.
            artifact = f"{len(tests)}." + b64encode(cell["output"].encode()).decode()
            labels = {"expected": list(case["expected"].values()),
                      "observed": [cell["observed"][k] for k in case["expected"]]}
            checks = [{"type": "equals", "metric": "echo", "value": artifact}]
            for i in range(len(case["expected"])):
                checks.append({
                    "type": "javascript", "metric": f"axis{i}",
                    "value": "const m = context.test.metadata;\n"
                             f"const ok = m.observed[{i}] === m.expected[{i}];\n"
                             "return {pass: ok, score: Number(ok), reason: 'label comparison'};",
                })
            tests.append({"vars": {"artifact": artifact}, "metadata": labels, "assert": checks})
    return tests


def offline(tests):
    require(CLI.is_absolute() and CLI.is_file(), "set PROMPTFOO_BIN to an installed absolute path")
    config = {"providers": ["echo"], "prompts": ["{{artifact}}"], "tests": tests}
    with tempfile.TemporaryDirectory(dir=os.environ.get("QQ_JOB_TMP", Path.home() / "tmp")) as tmp:
        root = Path(tmp)
        (root / "config.json").write_text(json.dumps(config))
        env = {"PATH": os.environ["PATH"], "HOME": tmp, "TMPDIR": tmp, "CI": "true",
               "PROMPTFOO_CONFIG_DIR": tmp, "PROMPTFOO_DISABLE_TELEMETRY": "1",
               "PROMPTFOO_DISABLE_UPDATE": "1", "PROMPTFOO_DISABLE_REMOTE_GENERATION": "1"}
        result = subprocess.run(
            ["unshare", "-Urn", CLI, "eval", "-c", "config.json", "--max-concurrency", "1",
             "--no-cache", "--no-share", "--no-write", "--no-progress-bar", "--no-table",
             "-o", "result.json"],
            env=env, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=180,
        )
        # Promptfoo uses 100 for assertion misses. Verify each one below.
        require(result.returncode in (0, 100),
                f"isolated Promptfoo failed ({result.returncode}), check unshare and CLI")
        report = json.loads((root / "result.json").read_bytes(), object_pairs_hook=unique_object)
        return report["results"]["results"]


def verify(tests, rows):
    require(isinstance(rows, list) and len(rows) == len(tests), "wrong number of replies")
    results = {}
    for row in rows:
        idx = row["testIdx"]
        require(type(idx) is int and 0 <= idx < len(tests) and idx not in results,
                "unknown or repeated reply")
        test = tests[idx]
        artifact = test["vars"]["artifact"]
        require(row["provider"]["id"] == "echo" and row["prompt"]["raw"] == artifact
                and row["response"]["output"] == artifact, f"echo mismatch at cell {idx}")
        parts = row["gradingResult"]["componentResults"]
        checks = test["assert"]
        require(len(parts) == len(checks), f"wrong assertion count at cell {idx}")
        labels = test["metadata"]
        outcomes = []
        for i, (part, check) in enumerate(zip(parts, checks)):
            require(part["assertion"] == check, f"assertion mismatch at cell {idx}")
            if i == 0:
                require(part["pass"] is True, f"echo check failed at cell {idx}")
                continue
            match = labels["expected"][i - 1] == labels["observed"][i - 1]
            require(part["reason"] == "label comparison" and part["pass"] is match,
                    f"invalid label comparison at cell {idx}")
            outcomes.append(part["pass"])
        require(row["success"] is all(outcomes), f"unexpected status at cell {idx}")
        results[idx] = outcomes
    return results


def summarize(cases, results):
    groups = {}
    for i, case in enumerate(cases):
        for j, (axis, expected) in enumerate(case["expected"].items()):
            key = (case["job"], case["role"], case["split"], axis, expected)
            group = groups.setdefault(key, {
                "job": case["job"], "role": case["role"], "split": case["split"],
                "axis": axis, "expected": expected, "pairs": 0, "baselineMatches": 0,
                "candidateMatches": 0, "improvements": [], "regressions": [],
                "bothMissed": [], "bothMatched": [],
            })
            before, after = results[2 * i][j], results[2 * i + 1][j]
            group["pairs"] += 1
            group["baselineMatches"] += before
            group["candidateMatches"] += after
            if before == after:
                outcome = "bothMatched" if before else "bothMissed"
            else:
                outcome = "improvements" if after else "regressions"
            group[outcome].append(case["id"])
    return list(groups.values())


def compare(raw):
    data = parse(raw)
    tests = make_tests(data["cases"])
    results = verify(tests, offline(tests))
    return {"inputSha256": hashlib.sha256(raw).hexdigest(), "variants": data["variants"],
            "mechanics": {"provider": "echo", "verifiedReplies": len(results), "inference": False},
            "suppliedLabelComparisons": summarize(data["cases"], results)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(compare(args.file.read_bytes()), indent=2))
    except Invalid as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, KeyError, TypeError, RecursionError, subprocess.TimeoutExpired):
        sys.exit("Cannot read input or verify isolated Promptfoo result")
