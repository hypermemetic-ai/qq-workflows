"""Measure one local instruction manifest or compare two in the same scope."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def check(ok, message):
    if not ok:
        raise ValueError(message)


def label(value):
    return isinstance(value, str) and value.strip() and value.strip() == value


def record(row, keys, where):
    check(isinstance(row, dict) and set(row) == set(keys), f"{where}: expected {keys}")


def inventory(path):
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    record(data, ("version", "role", "stage", "task", "layers", "decisions"), path)
    for key in ("version", "role", "stage", "task"):
        check(label(data[key]), f"invalid {key}")
    layers = data["layers"]
    check(isinstance(layers, dict) and layers, "expected layers")
    texts = {}
    lines = defaultdict(list)
    totals = {}
    for name, row in layers.items():
        check(label(name) and isinstance(row, dict), f"invalid layer {name!r}")
        missing = "missing" in row
        record(row, ("delivery", "missing") if missing else ("delivery", "basis", "file"), name)
        delivery = row["delivery"]
        check(delivery in ("injected", "advisory", "on-demand"), f"{name}: invalid delivery")
        if missing:
            check(label(row["missing"]), f"{name}: missing reason required")
            continue
        check(row["basis"] in ("source", "rendered", "captured") and label(row["file"]),
              f"{name}: invalid basis or file")
        raw = (path.parent / row["file"]).read_bytes()
        text = texts[name] = raw.decode("utf-8")
        check(text.strip() or (not raw and row["basis"] != "source"),
              f"{name}: empty source, mark unavailable layers missing")
        row.update(words=len(text.split()), chars=len(text), sha256=hashlib.sha256(raw).hexdigest())
        total = totals.setdefault(delivery, dict(words=0, chars=0))
        for metric in total:
            total[metric] += row[metric]
        if delivery == "injected":
            for number, line in enumerate(text.splitlines(), 1):
                if len(line.split()) >= 8:
                    lines[line].append([name, number])
    decisions = data["decisions"]
    check(isinstance(decisions, dict), "expected decisions object")
    for decision, entry in decisions.items():
        check(label(decision), "missing decision")
        record(entry, ("kind", "evidence", "resolution"), decision)
        check(entry["kind"] in ("overlap", "conflict") and label(entry["resolution"]),
              f"{decision}: expected kind and resolution")
        refs = entry["evidence"]
        check(isinstance(refs, list) and len(refs) >= 2, f"{decision}: need two citations")
        seen = set()
        for ref in refs:
            check(isinstance(ref, list) and len(ref) == 2 and all(map(label, ref)),
                  f"{decision}: expected [layer, quote]")
            name, quote = ref
            check(name in texts and quote in texts[name], f"{decision}: unmatched quote in {name}")
            check(not any(name == other and (quote in text or text in quote)
                          for other, text in seen), f"{decision}: nested or repeated citation")
            seen.add((name, quote))
    data["measured_by_delivery"] = totals
    data["repeated_injected_lines"] = [
        dict(locations=locations, words=len(line.split()))
        for line, locations in lines.items() if len(locations) > 1]
    return data


def compare(before, after):
    for key in ("role", "stage", "task"):
        check(before[key] == after[key], f"cannot compare different {key}")
    left, right = before["layers"], after["layers"]
    delta, excluded, totals = {}, {}, {}
    for name in sorted(left.keys() | right.keys()):
        a, b = left.get(name), right.get(name)
        if not a or not b:
            excluded[name] = "layer absent from one manifest"
        elif "missing" in a or "missing" in b:
            excluded[name] = "unmeasured"
        elif (a["delivery"], a["basis"]) != (b["delivery"], b["basis"]):
            excluded[name] = "delivery or measurement basis changed"
        else:
            changes = delta[name] = {k: b[k] - a[k] for k in ("words", "chars")}
            total = totals.setdefault(a["delivery"], dict(words=0, chars=0))
            for key in total:
                total[key] += changes[key]
    return dict(before=before, after=after, matched_delta=delta,
                matched_delta_by_delivery=totals, excluded=excluded)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("after", nargs="?", type=Path)
    args = parser.parse_args()
    try:
        result = inventory(args.manifest)
        if args.after:
            result = compare(result, inventory(args.after))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
