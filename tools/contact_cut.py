"""Make a regular 60 Hz cut and its contact map from a 120 Hz game camera log."""
import argparse
from bisect import bisect_left
import json
from pathlib import Path


def camera_ticks(camera):
    """One tick per recorded picture. The initial state has no video frame."""
    with Path(camera).open(encoding="utf8") as stream:
        header = stream.readline().split()
        if header.count("tick") != 1 or header.count("clock_ns") != 1:
            raise ValueError("Expected a game camera log with tick and clock_ns")
        tick, clock = header.index("tick"), header.index("clock_ns")
        ticks = []
        previous = None
        for i, line in enumerate(stream):
            row = line.split()
            if len(row) != len(header):
                raise ValueError(f"Incomplete camera row {i}")
            g = int(row[tick])
            if i == 0:
                if g != 0:
                    raise ValueError("Missing tick-zero state")
                continue
            now = int(row[clock])
            if previous is not None and now - previous not in (8333333, 8333334):
                raise ValueError(f"Expected a regular 120 Hz recording at row {i}")
            if g - (ticks[-1] if ticks else 0) not in (0, 1):
                raise ValueError(f"Missing or reversed game tick at row {i}")
            ticks.append(g)
            previous = now
    return ticks


def plan(camera, start, count, contacts, *, focus=None, phase=None):
    """Video indices start at zero. Contacts and focus are game ticks."""
    ticks = camera_ticks(camera)
    end = start + 2 * count
    if start < 0 or count < 1 or end > len(ticks):
        raise ValueError("Cut needs two recorded pictures per output picture")
    contacts = list(contacts)
    if not contacts or contacts != sorted(set(contacts)):
        raise ValueError("Give contact ticks once each in playing order")
    positions = {}
    for g in contacts:
        pos = bisect_left(ticks, g)
        if g <= 0 or not start <= pos < end or ticks[pos] != g:
            raise ValueError(f"First picture of tick {g} is outside the cut")
        positions[g] = pos
    if focus is not None:
        if focus not in positions or phase is not None:
            raise ValueError("Choose one listed contact as focus or specify a phase")
        phase = (positions[focus] - start) % 2
    if phase not in (0, 1):
        raise ValueError("Select the focus tick or phase 0 or 1")
    first = start + phase
    sampled = range(first, end, 2)
    events = []
    for g, pos in positions.items():
        j = bisect_left(sampled, pos)
        if j == count:
            raise ValueError(f"Extend the cut to show the response to tick {g}")
        source = sampled[j]
        events.append(dict(tick=g, onset=pos, event60=(pos-start)/2, picture=j,
                           marker=j if source == pos else None,
                           source=source, shown_tick=ticks[source], late120=source-pos,
                           picture_minus_event_ms=round((2*j-(pos-start))*1000/120, 3)))
    # Trim before select so n starts at zero in this segment. Do not shift audio.
    video_filter = (f"trim=start_frame={first}:end_frame={end},"
                    "select='not(mod(n,2))',settb=1/60,setpts=N")
    return dict(start=start, count=count, phase=phase, filter=video_filter, events=events,
                omitted=[e["tick"] for e in events if e["late120"]])


def check_selection(cut, indices):
    """Check actual source picture indices from a custom sampler before encoding."""
    first = cut["start"] + cut["phase"]
    if list(indices) != list(range(first, first + 2 * cut["count"], 2)):
        raise ValueError("Selected pictures do not match the regular cut")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("camera", type=Path)
    parser.add_argument("--start", type=int, required=True, help="zero-based source index before sampling")
    parser.add_argument("--count", type=int, required=True, help="output pictures at 60 Hz")
    parser.add_argument("--contacts", nargs="+", type=int, required=True, help="game ticks in order")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--focus", type=int, help="game tick that must appear exactly")
    selection.add_argument("--phase", type=int, choices=(0, 1), help="first or second picture in each pair")
    args = parser.parse_args()
    try:
        print(json.dumps(plan(**vars(args)), indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
