"""Find a second correction in a played strike return. All distances below are mm."""
import argparse
import json
import math
from pathlib import Path

OUTCOMES = ("hit", "guarded", "miss")
CONTACT = {"Hitstun": "hit", "Blockstun": "guarded", "Downed": "hit"}
LIMBS = ["head"] + [joint + "_" + side for side in "lr"
                     for joint in ("hand", "forearm", "upper_arm", "shin")]
TAIL = 40  # Same final quiet sample as the rule card.
FLOOR = 3  # Sole-height cue, not a measure of load.


def vector(value, size):
    if len(value) != size or not all(type(x) in (float, int) and math.isfinite(x) for x in value):
        raise ValueError("invalid position, sole or joint")
    return tuple(x * 1000 for x in value)


def runs(indices):
    """Inclusive intervals of consecutive samples."""
    start = end = None
    for i in indices:
        if start is None or i != end + 1:
            if start is not None:
                yield start, end
            start = i
        end = i
    if start is not None:
        yield start, end


def distances(points):
    return [0.] + [math.dist(x, y) for x, y in zip(points, points[1:])]


def block_return(rows, start, points, speed):
    """Show where the brace opens, even when it never stops and restarts."""
    stop = len(rows) - TAIL
    # Keep contact out of the paths. Separate the first few catch ticks
    # from the peaks, without assuming that Stand starts the release.
    def peak(p, width):
        ends = range(start + 8 + width - 1, stop)
        if not ends:
            return "n/a"
        def travel(i):
            return math.dist(p[i-width], p[i])
        i = max(ends, key=travel)
        return f"{travel(i):.1f}@g{rows[i]['tick']}"

    parts = [f"block g{rows[start]['tick']} through g{rows[stop-1]['tick']} "
             "mm per 6 ticks from +1, peak 1t/2t from +8"]
    for joint in ("hand_l", "hand_r", "pelvis"):
        v, p = speed[joint], points[joint]
        path = [f"{sum(v[i:min(i+6, stop)]):.0f}" for i in range(start+1, stop, 6)]
        parts.append(f"{joint} {','.join(path) or 'n/a'} peak {peak(p, 1)}/{peak(p, 2)}")
    return " | ".join(parts)


def catch_motion(rows, who, start, free, walking, incoming):
    """Trace floor paths in world space and isolated changes against the torso."""
    s = [row[who] for row in rows]
    def tick(i):
        return rows[i]["tick"]

    guard = next((i for i in range(free, len(s)) if s[i]["move"] == "guard"), None)
    if guard is None or guard > len(s) - TAIL or any(
            q["action"] != "Stand" or q["move"] != "guard" for q in s[guard:]):
        raise ValueError(f"{who} needs uninterrupted return and {TAIL} idle ticks")
    soles = [vector(q["soles"], 2) for q in s]
    place = [vector(q["place"], 2) for q in s]
    points = {j: [vector(q["joints"][j], 3) for q in s]
              for j in LIMBS + ["pelvis", "chest", "foot_l", "foot_r"]}
    speed = {j: distances(p) for j, p in points.items()}
    tail = len(s) - TAIL
    if any(max(v[tail:]) > 2.5 for v in speed.values()):
        raise ValueError(f"{who} has no quiet idle sample")
    quiet = [sum(speed["pelvis"][i:i+6]) <= 6 and sum(speed["chest"][i:i+6]) <= 6
             for i in range(len(s)-5)]

    feet = ["foot_l", "foot_r"]
    # Walking past a whiff includes a real last step. Start checking for a
    # restart once both feet first hold, not on the walk-to-Stand transition.
    if walking:
        still = (i for i in range(free, len(s))
                 if max(soles[i]) <= FLOOR and max(speed[j][i] for j in feet) <= 1)
        held = next((i for i, stop in runs(still) if stop - i >= 3), None)
        if held is None:
            raise ValueError("no hold after locomotion")
        start = free = held
        guard = next((i for i in range(max(guard, held), len(quiet)) if quiet[i]), None)
        if guard is None:
            raise ValueError("no settled torso after locomotion")

    flags, lifts = [], []
    for n, side in enumerate("lr"):
        foot, knee = feet[n], "shin_" + side
        air = list(runs(i for i in range(start, len(s)) if soles[i][n] > FLOOR))
        lifts.append(side.upper() + " " + (",".join(f"{tick(i)}-{tick(k)}" for i, k in air) or "-"))
        for (lift, down), (up, end) in zip(air, air[1:]):
            # Distinguish a repeated lift on the same support from alternating
            # steps and a foot already airborne when the blow arrives.
            transfer = any(soles[i][1-n] > FLOOR for i in range(down+1, up))
            if (lift > start or not incoming) and end > up and not transfer:
                flags.append(f"{foot} down g{tick(down+1)} up again g{tick(up)}")
        # Use path length, including the transition tick. Returning to the
        # original point can hide an entire step. Discount idle measurement noise.
        v = speed[foot]
        noise = max(0.25, max(v[tail:]))
        movement = [i for i in range(free, len(s)) if v[i] > noise]
        path = sum(v[i] for i in movement)
        if path > 10:
            flags.append(f"{foot} g{tick(movement[0])}-{tick(movement[-1])} Stand path {path:.1f}")

        # A correction can finish before Stand without a second lift. Look
        # for a new slide after the landed ankle has held for six ticks.
        for _, down in air:
            hold = 0
            for k in range(down + 1, free):
                if soles[k][n] > FLOOR:
                    break
                if v[k] <= noise:
                    hold += 1
                    if hold == 6:
                        mark = k
                elif hold < 6:
                    hold = 0
                if hold >= 6 and math.dist(points[foot][mark], points[foot][k]) > 10:
                    flags.append(f"{foot} planted g{tick(mark)} slides by g{tick(k)}")
                    break

        # Touchdown can be well before Stand. Look for a large step that
        # immediately reverses near the floor, excluding the contact impulse.
        for i in range(start + 2, len(s) - 1):
            if speed[knee][i] < 25 or min(soles[i][n], soles[i+1][n]) > FLOOR:
                continue
            a, b, c = points[knee][i-1:i+2]
            if sum((y-x)*(z-y) for x, y, z in zip(a, b, c)) < 0:
                flags.append(f"{knee} reversal g{tick(i)} {speed[knee][i]:.1f}/tick")

    # A planted sole can translate without ever lifting. A moving game
    # position (e.g. knockback) is different evidence from a visual reset.
    for i, end in runs(k for k in range(start, len(s)) if max(soles[k]) <= FLOOR):
        best = [0, 0]
        for k in range(i + 1, end + 1):
            if math.dist(place[i], place[k]) > 1:
                i = k
                continue
            drift = [math.dist(points[j][i][:2], points[j][k][:2]) for j in feet]
            if min(drift) > min(best):
                best, span = drift, (tick(i), tick(k))
        if min(best) > 20:
            flags.append(f"both grounded g{span[0]}-{span[1]} drift {best[0]:.1f}/{best[1]:.1f}")

    # Compare every six-tick path after guard entry with this fighter's
    # breathing in the same recording. Keep a reversal even if its net is zero.
    for joint in LIMBS:
        base = "pelvis" if joint.startswith("shin") else "chest"
        local = distances([tuple(x-y for x,y in zip(q, r))
                           for q,r in zip(points[joint], points[base])])
        paths = [sum(local[i:i+6]) for i in range(guard, len(s)-5)]
        idle = max(paths[-(TAIL-5):])
        # In a walk-out the arms can keep slowing as the trunk comes to
        # rest. Look for a new burst there, not the tail of the arm swing.
        distance, i = max(((d, k) for k, d in enumerate(paths, guard)
                           if quiet[k] and (not walking or d > sum(local[k-6:k]))),
                          default=(0, 0))
        if distance > max(6, 2 * idle):
            flags.append(f"{joint} g{tick(i)}-{tick(i+5)} path {distance:.1f} vs idle {idle:.1f}")
    why = "walk held" if walking else "Stand"
    summary = f"{who} {why} g{tick(free)} guard g{tick(guard)} lifts {' '.join(lifts)}"
    if who == "b" and incoming and s[start]["action"] == "Blockstun":
        summary += " | " + block_return(rows, start, points, speed)
    return summary, flags


def inspect_take(data, action, outcome, seat, miss_active):
    if (data["format"], data["kind"], data["hz"]) != ("three-sen-motion 1", "game", 120):
        raise ValueError("expected 120 Hz game rows")
    if (type(data["player"]) is not int or seat not in (1, 2) or data["player"] != seat
            or data["bodies"] != {"a": f"player {seat}", "b": f"player {3-seat}"}):
        raise ValueError("wrong seat or roles")
    rows = data["rows"]
    if not rows or any(type(r["tick"]) is not int or r["tick"] != rows[0]["tick"]+i
                       for i, r in enumerate(rows)):
        raise ValueError("need contiguous ticks")
    press = data["press"] - rows[0]["tick"]
    if type(data["press"]) is not int or not 0 <= press < len(rows):
        raise ValueError("marked press missing")
    if not action or action == "Stand":
        raise ValueError("name the last strike")

    def first(who, name, at):
        return next((i for i in range(at, len(rows)) if rows[i][who]["action"] == name), None)

    onset = first("a", action, press)
    if onset is None:
        raise ValueError(f"missing {action}")
    end = first("a", "Stand", onset)
    if end is None or any(r["a"]["action"] != action for r in rows[onset:end]):
        raise ValueError("use the final strike and its uninterrupted return")
    events = []
    for i in range(onset, end):
        q = rows[i]["b"]
        if q["action"] in CONTACT and q["at"] == 0:
            events.append((i, CONTACT[q["action"]]))
    if len(events) > 1 or (events[0][1] if events else "miss") != outcome:
        raise ValueError(f"expected one {outcome} route, found {events}")
    start = events[0][0] if events else onset + miss_active - 1
    if not onset <= start < end:
        raise ValueError("first active tick outside strike")
    results = []
    for who in "ab":
        free = first(who, "Stand", start)
        if free is None or any(q[who]["action"] != "Stand" for q in rows[free:]):
            raise ValueError(f"{who} needs a separate uninterrupted take")
        walk = not events and who == "b" and rows[start][who]["action"].startswith(("Walk", "Evade"))
        results.append(catch_motion(rows, who, start, free, walk, bool(events)))
    return results


def scan_pair(paths, action, name, miss_active, origins):
    status = 0
    for seat, path in enumerate(paths, 1):
        label = f"{name} P{seat} {path}"
        try:
            data = json.loads(path.read_text())
            if not data["checkout"]:
                raise ValueError("no source checkout")
            origins.add((data["checkout"], data["rules"], data.get("revision"),
                         json.dumps(data.get("replay_provenance"), sort_keys=True)))
            result = inspect_take(data, action, name, seat, miss_active)
        except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError, OverflowError) as exc:
            print(f"UNKNOWN {label}: {exc}")
            status = 2
            continue
        for summary, flags in result:
            if flags and not status:
                status = 3
            print(f"R4 LOOK {label} {summary} | {' / '.join(flags) or 'no return cue'}")
    return status


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", required=True, help="recorded action of the last blow")
    parser.add_argument("--miss-active", type=int, required=True,
                        help="first active tick from the recorded rules, counting the final action from 1")
    for name in OUTCOMES:
        parser.add_argument("--"+name, required=True, nargs=2, type=Path, metavar=("P1", "P2"))
    parser.add_argument("--extra", nargs=3, action="append", default=[], metavar=("OUTCOME", "P1", "P2"))
    args = parser.parse_args(argv)
    pairs = [(name, getattr(args, name)) for name in OUTCOMES]
    for name, one, two in args.extra:
        if name not in OUTCOMES:
            parser.error("use hit, guarded or miss for each extra pair")
        pairs.append((name, [Path(one), Path(two)]))
    origins = set()
    statuses = [scan_pair(paths, args.action, name, args.miss_active, origins) for name, paths in pairs]
    if len(origins) > 1:
        print("UNKNOWN mixed checkout, rules or replay provenance")
        return 2
    print("Review the marked ticks against planned steps. Judge the full motion in play.")
    return 2 if 2 in statuses else max(statuses)


if __name__ == "__main__":
    raise SystemExit(main())
