"""Trace a punch between two beats in saved three-sen-motion rows, without scoring it."""
import argparse
import json
import math
from pathlib import Path


def load(path):
    data = json.loads(path.read_text())
    if (data["format"], data["kind"], data["hz"]) != ("three-sen-motion 1", "game", 120):
        raise ValueError("expected 120 Hz game rows")
    press = data["press"]
    rows = data["rows"]
    if not rows or type(press) is not int or data["player"] not in (1, 2):
        raise ValueError("missing replay, seat or press")
    start = rows[0]["tick"]
    for i, row in enumerate(rows):
        if type(row["tick"]) is not int or row["tick"] != start + i:
            raise ValueError("expected contiguous integer ticks")
    if not start <= press <= rows[-1]["tick"]:
        raise ValueError("press outside replay")
    return data["player"], rows[press - start:]


def point(vector, size=3):
    if len(vector) != size or not all(math.isfinite(x) for x in vector):
        raise ValueError("invalid joint or placement")
    return vector


def direction(row):
    a, b = (point(row[side]["place"], 2) for side in ("a", "b"))
    length = math.dist(a, b)
    if length < 1e-6:
        raise ValueError("no line between fighters")
    return (b[0] - a[0]) / length, (b[1] - a[1]) / length


def sample(row, arm, axis):
    j = row["a"]["joints"]
    other = "l" if arm == "r" else "r"
    s, e, w, f = (point(j[k + "_" + arm]) for k in ("upper_arm", "forearm", "hand", "fist"))
    hip, free = point(j["pelvis"]), point(j["fist_" + other])
    a, b, c = math.dist(s, e), math.dist(e, w), math.dist(s, w)
    if min(a, b) < 1e-6:
        raise ValueError("missing arm segment")
    cosine = (a*a + b*b - c*c) / (2*a*b)
    elbow = math.degrees(math.acos(max(-1, min(1, cosine))))

    def forward(p, base):
        return 1000 * sum((p[i] - base[i]) * axis[i] for i in range(2))

    return (forward(free, hip), forward(s, hip), forward(f, s), elbow,
            1000 * (f[2] - s[2]), 1000 * s[2])


def contact(row):
    return row["b"]["action"] in ("Hitstun", "Blockstun") and row["b"]["at"] == 0


def trace(path, arm, first, next_hit, through, stop=None, marks=False):
    seat, rows = load(path)
    if not 1 <= first < next_hit < through <= len(rows):
        raise ValueError("need ordered beats and withdrawal inside the replay")
    if not marks:
        contacts = [i for i in range(first, next_hit + 1) if contact(rows[i-1])]
        if contacts != [first, next_hit]:
            raise ValueError(f"expected adjacent contacts, observed {contacts}. Use --marks for chosen beats")
    axis = direction(rows[first-1])
    control = divergence = None
    if stop:
        player, control = load(stop)
        if seat != player or control[:first] != rows[:first]:
            raise ValueError("stop branch differs through the first beat")
        opening = rows[first-1]["a"]["action"]
        if len(control) < through or any(
            contact(row) or row["a"]["action"] not in (opening, "Stand")
            for row in control[first:through]
        ):
            raise ValueError("need an uninterrupted stop control through the selected window")
    lines = []
    for t in range(first, through + 1):
        row = rows[t-1]
        values = sample(row, arm, axis)
        if control is not None:
            values += sample(control[t-1], arm, axis)[1:3]
            if divergence is None and row["a"]["joints"] != control[t-1]["a"]["joints"]:
                divergence = t
        lines.append((t, row["tick"], row["a"]["action"], *values))
    if control is not None and divergence is None:
        raise ValueError("no change from the stop branch in the selected window")
    return lines, divergence


def largest_lag(lines, next_hit):
    """Find a passage to inspect, including deliberate loading before a strike."""
    samples = [(t, s, r) for t, _, _, _, s, r, *_ in lines]
    start = best = None
    for (prev, old_s, old_r), (t, shoulder, reach) in zip(samples, samples[1:]):
        if t > next_hit:
            break
        if shoulder > old_s and reach < old_r:
            if start is None:
                start, initial = prev, old_r
            loss = initial - reach
            if best is None or loss > best[0]:
                best = loss, start, t
        else:
            start = None
    return best


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("rows", type=Path)
    p.add_argument("arm", choices=["l", "r"], help="next striking arm")
    for name in ("first", "next_hit", "through"):
        p.add_argument(name, type=int, help="120 Hz tick, first input = 1")
    p.add_argument("--stop", type=Path, help="matching replay without the continuation")
    p.add_argument("--marks", action="store_true", help="use explicit beats even on a miss")
    args = p.parse_args()
    try:
        lines, divergence = trace(args.rows, args.arm, args.first, args.next_hit,
                                  args.through, args.stop, args.marks)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        p.error(str(exc))
    print("Chosen marks" if args.marks else "Contacts", args.first, args.next_hit,
          "· game ticks, not film frames · next arm", args.arm)
    print("mm along fight line at first beat. Other fist and shoulder from pelvis, reach from shoulder.")
    print("elbow in degrees · rise = fist minus shoulder height · z = shoulder height in mm")
    if args.stop:
        print(f"First striker joint difference at t{divergence}."
              " stop-S and stop-R are shoulder and reach without the next punch")
    print("    t     g action          other shoulder   reach   elbow    rise       z"
          + ("  stop-S  stop-R" if args.stop else ""))
    for t, g, action, *values in lines:
        mark = "*" if t in (args.first, args.next_hit) else " "
        print(f"{mark}{t:4} {g:5} {action:13}" + "".join(f"{v:8.1f}" for v in values))
    lag = largest_lag(lines, args.next_hit)
    if lag:
        loss, start, end = lag
        print(f"t{start}–{end} · largest drop in reach while shoulder advances ({loss:.1f} mm)."
              " Does this load the blow or delay it?")


if __name__ == "__main__":
    main()
