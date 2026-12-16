"""Trace guard contact and returns. Use entry for close guard, handoff for replies or travel for joint steps."""
import argparse
from itertools import groupby
import json
import math
import sys
from pathlib import Path

OUTCOMES = ("hit", "guarded", "miss")
CONTACT = {"Hitstun": "hit", "Blockstun": "guarded", "Downed": "hit"}
LIMBS = ["head"] + [joint + "_" + side for side in "lr"
                     for joint in ("hand", "forearm", "upper_arm", "shin")]
TAIL = 40  # Same final quiet sample as the rule card.
FLOOR = 3  # Sole-height cue, not a measure of load.
KNEE_STEP = 25  # mm at 120 Hz
COVER_TICKS = range(-2, 9)  # Include the approach. Read displayed ticks from the clip.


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


def cover_windows(data, last):
    """Measure each catch separately. Never include a subsequent contact."""
    rows = data["rows"]
    windows = {}
    for i, row in enumerate(rows[:last+1]):
        if (row["tick"] < data["press"] or row["b"]["action"] != "Blockstun"
                or row["b"]["at"] != 0):
            continue
        samples = {}
        for dt in COVER_TICKS:
            j = i + dt
            if not 0 <= j < len(rows):
                continue
            q = rows[j]["b"]
            if j > i and q["action"] in CONTACT and q["at"] == 0:
                break
            for joint in ("hand_l", "forearm_l", "hand_r", "forearm_r"):
                a = vector(q["joints"][joint], 3)
                for base in ("head", "chest"):
                    b = vector(q["joints"][base], 3)
                    samples.setdefault((joint, base), {})[dt] = tuple(x-y for x, y in zip(a, b))
        windows[row["tick"]] = samples
    return windows


def cover_trace(windows):
    parts = []
    for g, window in windows.items():
        offsets = window["hand_l", "head"].keys()
        parts.append(f"cover g{g} ticks {min(offsets):+}..{max(offsets):+} mm from block tick")
        for (joint, base), path in window.items():
            if base == "head":
                dz = ",".join(str(round(p[2]-path[0][2])) for p in path.values())
                parts.append(f"{joint} head dz {dz}")
            travel = ",".join(str(round(math.dist(p, path[0]))) for p in path.values())
            parts.append(f"{base} 3D {travel}")
    return " | ".join(parts)


def cover_changes(data, windows, prior, last):
    """When the catch was meant to stay put, locate changes including at touch."""
    before = cover_windows(prior, last)
    if (not prior["checkout"] or not data["case"] or not data["source"]
            or any(data[k] != prior[k] for k in ("case", "source", "press"))
            or windows.keys() != before.keys()):
        raise ValueError("guard control needs matching inputs and block ticks")
    changes = []
    for g, window in windows.items():
        if any(len(w["hand_l", "head"]) != len(COVER_TICKS) for w in (window, before[g])):
            raise ValueError(f"incomplete guard comparison at g{g}")
        for dt in COVER_TICKS:
            a, b = (d["rows"][g+dt-d["rows"][0]["tick"]] for d in (data, prior))
            if any(a[who][k] != b[who][k] for who in "ab" for k in ("action", "at")):
                raise ValueError(f"guard control action clocks differ at g{g+dt}")
        delta, tick, joint, base = max(
            (math.dist(p, before[g][key][dt]), g+dt, *key)
            for key, path in window.items() for dt, p in path.items())
        if round(delta, 1):
            changes.append(f"cover g{g} changed vs control: {joint} relative to {base} "
                           f"{delta:.1f} at g{tick}")
    return changes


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


def support_gaps(soles, free):
    """Locate a change of supporting foot with neither sole down in between."""
    for i, end in runs(k for k in range(free, len(soles)) if min(soles[k]) > FLOOR):
        if not i or end + 1 == len(soles):
            continue
        before = [s <= FLOOR for s in soles[i-1]]
        after = [s <= FLOOR for s in soles[end+1]]
        if sum(before) == sum(after) == 1 and before != after:
            yield i, end, max(min(soles[k]) for k in range(i, end+1))


def guard_pulse(speed, soles, start, guard):
    """Find a second whole-body movement that arm paths relative to the chest can hide."""
    if guard - 6 <= start or any(max(s) > FLOOR for s in soles[guard:guard+6]):
        return
    paths = {}
    for joint in ("pelvis", "chest"):
        v = speed[joint]
        before, entry, after = (sum(v[i:i+6]) for i in (guard-6, guard, guard+6))
        idle = max(sum(v[i:i+6]) for i in range(len(v)-TAIL, len(v)-5))
        if entry <= max(6, 2 * max(before, after, idle)):
            return
        paths[joint] = f"{before:.1f}/{entry:.1f}/{after:.1f}"
    return " ".join(f"{j} {path}" for j, path in paths.items())


def sole_trace(soles, first_tick, press):
    """Show the transfer even when it finishes before the strike lands."""
    def near_floor(i):
        left, right = soles[i]
        if left <= FLOOR:
            return "LR" if right <= FLOOR else "L"
        return "R" if right <= FLOOR else "clear"

    parts = [f"soles within {FLOOR} mm, press g{press}"]
    # Include the last tick before the marked input, when recorded.
    indices = range(max(0, press - first_tick - 1), len(soles))
    for state, group in groupby(indices, near_floor):
        start = end = next(group)
        peak = min(soles[start])
        for end in group:
            peak = max(peak, min(soles[end]))
        span = f"g{first_tick+start}" + (f"-{first_tick+end}" if end > start else "")
        height = f" (lower sole peak {peak:.1f} mm)" if state == "clear" else ""
        parts.append(f"{state} {span}{height}")
    return " | ".join(parts)


def retreats(gaps):
    """Locate each approach, retreat and renewed approach on the Stand path's 10 mm scale."""
    far = 0
    near = peak = None
    for i, gap in enumerate(gaps):
        if peak is not None:
            if gap > gaps[peak]:
                peak = i
            elif gaps[peak] - gap > 10:
                yield near, peak
                near, peak = i, None
        elif near is not None:
            if gap < gaps[near]:
                near = i
            elif gap - gaps[near] > 10:
                peak = i
        elif gap > gaps[far]:
            far = i
        elif gaps[far] - gap > 10:
            near = i


def swing_returns(points, place, soles, start, side, foot, tick):
    ankle = points[foot]
    for lift, end in runs(i for i in range(start, len(soles)) if soles[i][side] > FLOOR):
        plant = end + 1
        if plant == len(soles):
            continue
        # Work in the floor plane. Vertical travel through the apex isn't a reversal.
        gaps = [math.dist(p[:2], ankle[plant][:2]) for p in ankle[lift:plant+1]]
        for low, high in retreats(gaps):
            a, b = lift + low, lift + high

            def shift(track):
                return math.dist(track[a][:2], track[b][:2])

            yield (f"{foot} g{tick(a)}-{tick(b)} away from plant g{tick(plant)} "
                   f"{gaps[high]-gaps[low]:.1f} mm (ankle {shift(ankle):.1f}, "
                   f"pelvis {shift(points['pelvis']):.1f}, place {shift(place):.1f})")


def knee_cues(points, speed, soles, start, n, tick):
    """Look for sudden reversals near touchdown and jumps over a planted foot."""
    knee, foot = "shin_" + "lr"[n], "foot_" + "lr"[n]
    v = speed[knee]
    seen = set()
    # Touchdown can be well before Stand. Exclude the contact impulse.
    for i in range(start + 2, len(v) - 1):
        if v[i] < KNEE_STEP or min(soles[i][n], soles[i+1][n]) > FLOOR:
            continue
        a, b, c = points[knee][i-1:i+2]
        if sum((y-x)*(z-y) for x, y, z in zip(a, b, c)) < 0:
            seen.add(i)
            yield f"{knee} reversal g{tick(i)} {v[i]:.1f}/tick"

    # Prefer the shortest witness. Two small steps can form one abrupt
    # change at 120 Hz. Discount travel already in progress on either side.
    for width in (1, 2):
        for i in range(start + 2, len(v) - width):
            end = i + width - 1
            if i in seen or end in seen:
                continue
            travel = math.dist(points[knee][i-1], points[knee][end])
            if travel - width * max(v[i-1], v[end+1]) <= KNEE_STEP:
                continue
            if max(soles[k][n] for k in range(i-1, end+1)) > FLOOR:
                continue
            if any(sum(speed[j][i:end+1]) > 3 for j in (foot, "pelvis")):
                continue
            seen.update((i, end))
            span = str(tick(i)) if i == end else f"{tick(i)}-{tick(end)}"
            yield f"{knee} planted jump g{span} {travel:.1f} mm"


def catch_motion(rows, who, start, free, walking, incoming, press):
    """Trace floor paths in world space and isolated changes against the torso."""
    s = [row[who] for row in rows]
    def tick(i):
        return rows[i]["tick"]

    guard = next((i for i in range(free, len(s)) if s[i]["move"] == "guard"), None)
    if guard is None or guard > len(s) - TAIL or any(
            q["action"] != "Stand" or q["move"] != "guard" for q in s[guard:]):
        raise ValueError(f"{who} needs uninterrupted return and {TAIL} idle ticks")
    # The drawing can change before the feet settle or after control returns.
    # A bystander already in guard has no switch to inspect.
    switch = next((i for i in range(guard, start, -1) if s[i-1]["move"] != "guard"), None)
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
    flags = [cue for n, foot in enumerate(feet)
             for cue in swing_returns(points, place, soles, start, n, foot, tick)]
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

    lifts = []
    if not walking:
        for i, end, peak in support_gaps(soles, free):
            flags.append(f"both soles clear g{tick(i)}-{tick(end)} peak {peak:.1f}")
        pulse = guard_pulse(speed, soles, start, guard)
        if pulse:
            flags.append(f"guard surge g{tick(guard)}-{tick(guard+5)} mm per 6 ticks {pulse}")
    for n, side in enumerate("lr"):
        foot = feet[n]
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

        flags.extend(knee_cues(points, speed, soles, start, n, tick))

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
    if switch is not None:
        # Hand shape and head angle can change with almost no joint travel.
        summary += f" | hands and head, consecutive frames g{tick(max(0, switch-6))}-{tick(switch+6)}"
    summary += " | " + sole_trace(soles, tick(0), press)
    if who == "b" and incoming and s[start]["action"] == "Blockstun":
        summary += " | " + block_return(rows, start, points, speed)
    return summary, flags


def marked_press(data, seat):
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
    return rows, press


def strike_start(data, action, outcome, seat, miss_active):
    rows, press = marked_press(data, seat)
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
    return start


def inspect_take(data, action, outcome, seat, miss_active, control=None):
    start = strike_start(data, action, outcome, seat, miss_active)
    rows = data["rows"]
    results = []
    for who in "ab":
        free = next((i for i in range(start, len(rows)) if rows[i][who]["action"] == "Stand"), None)
        if free is None or any(q[who]["action"] != "Stand" for q in rows[free:]):
            raise ValueError(f"{who} needs a separate uninterrupted take")
        walk = outcome == "miss" and who == "b" and rows[start][who]["action"].startswith(("Walk", "Evade"))
        summary, flags = catch_motion(rows, who, start, free, walk, outcome != "miss", data["press"])
        if who == "b" and outcome == "guarded":
            windows = cover_windows(data, start)
            summary += " | " + cover_trace(windows)
            if control is not None:
                last = strike_start(control, action, outcome, seat, miss_active)
                flags.extend(cover_changes(data, windows, control, last))
        results.append((summary, flags))
    return results


def scan_pair(paths, action, name, miss_active, origins, controls=None):
    status = 0
    for seat, path in enumerate(paths, 1):
        label = f"{name} P{seat} {path}"
        try:
            data = json.loads(path.read_text())
            if not data["checkout"]:
                raise ValueError("no source checkout")
            origins.add((data["checkout"], data["rules"], data.get("revision"),
                         json.dumps(data.get("replay_provenance"), sort_keys=True)))
            control = None
            if controls:
                label += f" vs {controls[seat-1]}"
                control = json.loads(controls[seat-1].read_text())
            result = inspect_take(data, action, name, seat, miss_active, control)
        except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError, OverflowError) as exc:
            print(f"UNKNOWN {label}: {exc}")
            status = 2
            continue
        for summary, flags in result:
            if flags and not status:
                status = 3
            print(f"R4 LOOK {label} {summary} | {' / '.join(flags) or 'no return cue'}")
    return status


def entry_steps(old, new, i):
    """Compare the step into the action separately from the next five ticks."""
    if i < 1 or i + 5 >= len(new):
        raise ValueError("need the preceding tick and six ticks of motion")
    changes, flags = [], []
    for who in "ab":
        for joint in LIMBS + ["foot_l", "foot_r", "pelvis", "chest"]:
            def travel(rows):
                points = [vector(r[who]["joints"][joint], 3) for r in rows[i-1:i+6]]
                return distances(points)[1:]
            a, b = travel(old), travel(new)
            # A smaller first step can hide the same jump one tick later.
            x, y = max(a), max(b)
            change = max(b[0] - a[0], y - x)
            moved = round(y, 1) == round(x, 1) and round(y - a[b.index(y)], 1) > 0
            label = (f"{who}.{joint} first {a[0]:.2f}->{b[0]:.2f} "
                     f"peak {x:.2f}@{old[i+a.index(x)]['tick']}->{y:.2f}@{new[i+b.index(y)]['tick']}")
            if round(change, 1) > 0 or moved:
                flags.append(label)
            changes.append((max(abs(u-v) for u, v in zip(a, b)), b[0], label))
    return flags, max(changes)[-1]


def played_take(path, seat, origin):
    data = json.loads(path.read_text())
    rows, press = marked_press(data, seat)
    if not all(data[k] for k in ("case", "source", "checkout")):
        raise ValueError("missing replay or origin")
    origin.add((data["checkout"], data["rules"], data.get("revision"),
                json.dumps(data.get("replay_provenance"), sort_keys=True)))
    return data, rows, press


def entry_take(path, seat, action, origin, prefixes, version):
    data, rows, press = played_take(path, seat, origin)
    if action is not None:
        if not press or rows[press-1]["a"]["action"] != "Stand" or rows[press]["a"]["action"] != action:
            raise ValueError(f"expected Stand into {action} on the marked tick")
        # Stance edits can change the guard. Within each build all branches must
        # start from the very same played history, including the other fighter.
        prefix = rows[:press]
        if prefix != prefixes.setdefault(version, prefix):
            raise ValueError("different approach or guard before the first press")
    return data


def matched_rows(control, trial):
    old, new = control["rows"], trial["rows"]
    if (any(control[k] != trial[k] for k in ("case", "source", "press"))
            or len(old) != len(new) or old[0]["tick"] != new[0]["tick"]
            or any(a[w][k] != b[w][k] for a, b in zip(old, new)
                   for w in "ab" for k in ("action", "at", "place"))):
        raise ValueError("input, action clock or placement changed against control")
    return old, new


def entry_windows(control, trial, action):
    old, new = matched_rows(control, trial)
    if action is not None:
        return [(trial["press"] - new[0]["tick"], f"a Stand->{action}")]
    joins = [(i, f"{w} walk->Stand") for i in range(1, len(new)) for w in "ab"
             if new[i-1][w]["action"] in ("WalkForward", "WalkBack")
             and new[i][w]["action"] == "Stand"]
    if not joins:
        raise ValueError("no walk into Stand")
    return joins


def joint_travel(rows, who, joint, parent):
    """One-tick travel in world axes, with and without the parent's translation."""
    world, relative = [], []
    for row in rows:
        points = row[who]["joints"]
        tip, base = vector(points[joint], 3), vector(points[parent], 3)
        world.append(tip)
        relative.append(tuple(x-y for x, y in zip(tip, base)))
    return distances(world), distances(relative)


def travel_main(argv):
    parser = argparse.ArgumentParser(description=(
        "Compare matched NAME-p1.json and NAME-p2.json on the original and fitted fighters. "
        "Trace each peak and requested step with its neighbours."))
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("name")
    parser.add_argument("--joint", required=True)
    parser.add_argument("--parent", required=True)
    parser.add_argument("--tick", type=int, action="append", default=[], help="played tick ending the step")
    args = parser.parse_args(argv)
    if not args.name or Path(args.name).name != args.name or args.joint == args.parent:
        parser.error("use a case name and two distinct joints")
    origins = [set(), set()]
    lines = []
    for seat in (1, 2):
        try:
            old, new = matched_rows(*(entry_take(root / f"{args.name}-p{seat}.json",
                                                 seat, None, origins[v], {}, v)
                                      for v, root in enumerate((args.old, args.new))))
            if any(a[w]["move"] != b[w]["move"] for a, b in zip(old, new) for w in "ab"):
                raise ValueError("different moves against control")
            requested = {tick-old[0]["tick"] for tick in args.tick}
            if len(old) < 2 or any(not 1 <= i < len(old) for i in requested):
                raise ValueError("need both ticks of the step")
            for who in "ab":
                ow, op = joint_travel(old, who, args.joint, args.parent)
                nw, np = joint_travel(new, who, args.joint, args.parent)
                steps = range(1, len(old))
                peaks = {max(steps, key=s.__getitem__) for s in (ow, op, nw, np)}
                for i in sorted({j for p in peaks | requested for j in (p-1, p, p+1) if j in steps}):
                    lines.append(f"P{seat} {who} g{old[i]['tick']} {old[i][who]['action']} "
                                 f"world {ow[i]:.2f}->{nw[i]:.2f} relative {op[i]:.2f}->{np[i]:.2f}")
        except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError, OverflowError) as exc:
            print(f"UNKNOWN {args.name} P{seat}: {exc}")
            return 2
    if any(len(group) != 1 for group in origins):
        print("UNKNOWN mixed sources within one side of the comparison")
        return 2
    print(f"{args.name} {args.joint} relative to {args.parent}, mm per tick, old->new. "
          "World axes retain rotation. Inspect in play.")
    print(*lines, sep="\n")
    return 0


def entry_main(argv):
    parser = argparse.ArgumentParser(description=(
        "Compare both seats in OLD and NEW directories of NAME-p1.json and NAME-p2.json. "
        "List each first input from the same guard. Use separate calls for different approaches."))
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--fork", nargs=2, action="append", default=[], metavar=("NAME", "ACTION"),
                        help="marked first tick leaving Stand, with the recorded action name")
    parser.add_argument("--stop", action="append", default=[], metavar="NAME",
                        help="trace every walk into Stand for either fighter in this replay")
    args = parser.parse_args(argv)
    if not args.fork and not args.stop:
        parser.error("supply --fork cases or --stop")
    cases = args.fork + [(name, None) for name in args.stop]
    if any(not name or Path(name).name != name for name, _ in cases):
        parser.error("use a case name inside each replay directory")
    if any(not action or action == "Stand" for _, action in args.fork):
        parser.error("a first input must leave Stand")
    if args.fork and len({action for _, action in args.fork}) < 2:
        parser.error("compare at least two distinct first actions from guard")
    origins = [set(), set()]
    status = 0
    for seat in (1, 2):
        prefixes = {}
        for name, action in cases:
            label = f"{name} P{seat}"
            try:
                control, trial = (entry_take(root / f"{name}-p{seat}.json", seat, action,
                                             origins[v], prefixes, v)
                                  for v, root in enumerate((args.old, args.new)))
                old, new = control["rows"], trial["rows"]
                joins = entry_windows(control, trial, action)
                for i, join in joins:
                    flags, summary = entry_steps(old, new, i)
                    if flags and not status:
                        status = 3
                    print(f"{'LOOK' if flags else 'TRACE'} {label} g{new[i]['tick']} {join} "
                          f"{' / '.join(flags) or summary}")
            except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError, OverflowError) as exc:
                print(f"UNKNOWN {label}: {exc}")
                status = 2
    if any(len(group) > 1 for group in origins):
        print("UNKNOWN mixed sources within one side of the comparison")
        return 2
    print("Distances in mm. Inspect added or displaced steps in play, including any contact.")
    return status


def handoff_step(wait, reply, who, tick, action):
    """Compare the first step from the same played exit, including the other fighter."""
    rows, branch = wait["rows"], reply["rows"]
    i = tick - rows[0]["tick"]
    if (not 1 <= i < min(len(rows), len(branch)) or tick <= wait["press"]
            or wait["press"] != reply["press"] or rows[:i] != branch[:i]):
        raise ValueError("need the same marked move and played history through the preceding tick")
    last, idle, start = rows[i-1][who], rows[i][who], branch[i][who]
    if idle["action"] != "Stand" or last["action"] == "Stand":
        raise ValueError("expected the transition into Stand in the waiting take")
    if action == "Stand" or start["action"] != action or start["at"] != 1:
        raise ValueError(f"expected the first tick of {action}")

    def steps(a, b):
        return [math.dist(vector(a["joints"][j], 3), vector(b["joints"][j], 3))
                for j in ("foot_l", "foot_r")]

    def pair(values):
        return f"{values[0]:.2f}/{values[1]:.2f}"

    def place(q):
        return math.dist(vector(last["place"], 2), vector(q["place"], 2))

    gap, travel = steps(idle, start), steps(last, start)
    # Small motions in opposite directions can separate without either jumping.
    shifted = [min(distance, delta) > 10 for distance, delta in zip(travel, gap)]
    # A purposeful first step can move one foot as the fighter advances.
    look = all(shifted) or (place(start) == place(idle) == 0 and any(shifted))
    return look, (f"{last['action']} -> {action} place wait/start {place(idle):.2f}/{place(start):.2f} "
                  f"ankles wait {pair(steps(last, idle))} start {pair(travel)} "
                  f"apart {pair(gap)} soles before {pair(vector(last['soles'], 2))} "
                  f"wait {pair(vector(idle['soles'], 2))} start {pair(vector(start['soles'], 2))}")


def handoff_main(argv):
    parser = argparse.ArgumentParser(description="Check feet on the first free tick against waiting.")
    parser.add_argument("--body", required=True, choices=("a", "b"))
    parser.add_argument("--tick", required=True, type=int)
    parser.add_argument("--wait", required=True, nargs=2, metavar=("P1", "P2"))
    parser.add_argument("--start", nargs=3, action="append", required=True, metavar=("ACTION", "P1", "P2"))
    args = parser.parse_args(argv)
    origins = set()
    status = 0
    for seat, path in enumerate(args.wait, 1):
        try:
            wait, _, _ = played_take(Path(path), seat, origins)
            for action, p1, p2 in args.start:
                path = p1 if seat == 1 else p2
                reply, _, _ = played_take(Path(path), seat, origins)
                look, details = handoff_step(wait, reply, args.body, args.tick, action)
                print(f"{'LOOK' if look else 'TRACE'} P{seat} {args.body} g{args.tick} {details} {path}")
                if look:
                    status = 3
        except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError, OverflowError) as exc:
            print(f"UNKNOWN P{seat} {path}: {exc}")
            return 2
    if len(origins) != 1:
        print("UNKNOWN mixed sources across the handoff")
        return 2
    print("Anatomical left/right in mm. Check support in play and scan the waiting return separately.")
    return status


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["handoff"]:
        return handoff_main(argv[1:])
    if argv[:1] == ["travel"]:
        return travel_main(argv[1:])
    if argv[:1] == ["entry"]:
        return entry_main(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", required=True, help="recorded action of the last blow")
    parser.add_argument("--miss-active", type=int, required=True,
                        help="first active tick from the recorded rules, counting the final action from 1")
    for name in OUTCOMES:
        parser.add_argument("--"+name, required=True, nargs=2, type=Path, metavar=("P1", "P2"))
    parser.add_argument("--extra", nargs=3, action="append", default=[], metavar=("OUTCOME", "P1", "P2"))
    parser.add_argument("--guard-control", nargs=2, type=Path, action="append", metavar=("P1", "P2"),
                        help="flag changes to the catch against earlier rows, once per guarded pair")
    args = parser.parse_args(argv)
    pairs = [(name, getattr(args, name)) for name in OUTCOMES]
    for name, one, two in args.extra:
        if name not in OUTCOMES:
            parser.error("use hit, guarded or miss for each extra pair")
        pairs.append((name, [Path(one), Path(two)]))
    origins = set()
    if args.guard_control and len(args.guard_control) != sum(name == "guarded" for name, _ in pairs):
        parser.error("supply one --guard-control per guarded pair, in order")
    controls = iter(args.guard_control or [])
    statuses = [scan_pair(paths, args.action, name, args.miss_active, origins,
                          next(controls, None) if name == "guarded" else None)
                for name, paths in pairs]
    if len(origins) > 1:
        print("UNKNOWN mixed checkout, rules or replay provenance")
        return 2
    print("Check the marked ticks in the full exchange. These traces cannot establish feel at speed.")
    return 2 if 2 in statuses else max(statuses)


if __name__ == "__main__":
    raise SystemExit(main())
