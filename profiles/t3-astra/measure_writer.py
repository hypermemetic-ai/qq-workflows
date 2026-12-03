"""Measure one cold seed and consecutive warm replies using private writer state."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile

# Isolated Python (-I) omits the script directory from sys.path.
spec = importlib.util.spec_from_file_location("astra_reply", Path(__file__).with_name("astra_reply.py"))
writer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(writer)

HELP = """Supply a JSON array of at least three sequential packets from one real long
conversation (see astra_reply.py --help). Include recent history in the first
packet. Use successive packets, preserve the overlap, and keep the selected
instance/account fixed. This makes real Codex calls when used with real settings.
Run under qq-job on infer1. The writer uses a temporary private directory for
this measurement, leaving the planner's writer pointer and drafts intact.

The JSON report contains no conversation text. Each row records per-turn tokens,
time, UUID, bytes sent and resolved home. On a verified append, the preceding
request's input is the common prefix up to prompt framing. The diagnostic rounds
that measured input down to cache blocks and caps the coverage estimate at
100%. Each warm turn must resume, demonstrate cache reuse, and charge less
uncached input than the cold seed. A failed check prints the report and exits 1.
"""


def measure(home, thread, packets, folder, block):
    if not isinstance(packets, list) or len(packets) < 3:
        raise ValueError("supply a cold seed plus at least two warm packets")
    initial = packets[0]
    seed = writer.seed(writer.visible_messages(initial) or [])
    if not seed:
        raise ValueError("the cold seed needs complete messages within the seed bounds")
    rows = []
    failures = []
    last_key = None
    for index, packet in enumerate(packets):
        if packet["provider_instance"] != initial["provider_instance"]:
            raise ValueError("provider_instance changed across measurement packets")
        if packet["messages"] is None:
            raise ValueError("measurement needs available history on every turn")
        result = writer.review(home, thread, folder, packet)
        key = json.loads((folder / "state.json").read_bytes())["key"]
        if key == last_key:
            raise ValueError("duplicate packet reused a saved result instead of measuring a turn")
        last_key = key
        usage = result["usage"]
        total, cached, output = (usage[key] for key in ("input_tokens", "cached_input_tokens", "output_tokens"))
        if not 0 <= cached <= total or output < 0:
            raise ValueError("invalid measured token counts")
        row = {key: result[key] for key in ("mode", "session", "elapsed_seconds", "delta_bytes", "codex_home")}
        row.update(turn=index + 1, input_tokens=total, cached_input_tokens=cached,
                   uncached_input_tokens=total - cached, output_tokens=output)
        if index:
            cold = rows[0]
            if result["session"] != cold["session"] or result["mode"] != "resume":
                failures.append(f"turn {index + 1} did not resume the measured session")
            elif result["codex_home"] != cold["codex_home"]:
                failures.append(f"turn {index + 1} changed account home")
            else:
                previous_input = rows[-1]["input_tokens"]
                prefix = (min(previous_input, total) // block) * block
                row["estimated_cacheable_prefix_tokens"] = prefix
                row["estimated_prefix_coverage"] = min(1, cached / prefix) if prefix else None
                if not prefix or not cached or total - cached >= cold["uncached_input_tokens"]:
                    failures.append(f"turn {index + 1} did not demonstrate lower uncached input and reuse")
        rows.append(row)
    return {"passed": not failures, "cache_block_tokens": block, "seed_messages": len(seed),
            "seed_text_chars": sum(len(row["text"]) for row in seed), "turns": rows, "failures": failures}


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=HELP,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("packets", type=Path, help="private file of chronological writer packets")
    parser.add_argument("--cache-block-tokens", type=int, default=128, help="cache rounding unit (default 128)")
    args = parser.parse_args()
    if args.cache_block_tokens <= 0:
        parser.error("cache block size must be positive")
    packets = json.loads(args.packets.read_text(encoding="utf-8-sig"))
    home = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3").resolve()
    # A fixture/export may be measured outside its source thread. Use a fresh
    # cwd and state for each measurement, even when measuring the current parent.
    with tempfile.TemporaryDirectory(prefix=".writer-measure-", dir=args.packets.resolve().parent) as folder:
        report = measure(home, packets[0]["thread_id"], packets, Path(folder), args.cache_block_tokens)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, IndexError, OSError, TypeError, ValueError, RuntimeError) as error:
        sys.exit(f"Writer measurement unavailable: {error}")
