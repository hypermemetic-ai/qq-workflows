"""Locate saved ZOZO pin targets and bending fields on the material panels."""
import argparse
from html import escape
import json
import math
from pathlib import Path
import tomllib

import numpy as np


def check_panel_change(setting, panel, before, after, *, expected):
    """Check a single-panel trial on the same ordered vertices before solving."""
    panel, before, after = map(np.asarray, (panel, before, after))
    if panel.ndim != 1 or panel.shape != before.shape or panel.shape != after.shape:
        raise ValueError(f"{setting}: need one label and two scalar values per vertex")
    if panel.dtype.kind != "U" or np.any(panel == "") or not expected:
        raise ValueError(f"{setting}: supply named panels and the intended panel")
    if not np.isfinite(before).all() or not np.isfinite(after).all():
        raise ValueError(f"{setting}: non-finite input")

    changed = before != after
    names, counts = np.unique(panel[changed], return_counts=True)
    touched = dict(zip(names.tolist(), counts.tolist()))
    touched.setdefault(expected, 0)
    report = ", ".join(f"{name}={count}" for name, count in touched.items())
    if not touched[expected] or len(touched) != 1:
        raise ValueError(f"{setting}: expected changes only on {expected}, got {report}")
    print(f"{setting}: changed vertices on {report}")
    return touched


def array(folder, name, dtype, shape):
    path = folder / (name + ".bin")
    if path.stat().st_size != np.prod(shape) * np.dtype(dtype).itemsize:
        raise ValueError(f"Unexpected size for {path}")
    values = np.fromfile(path, dtype).reshape(shape)
    if not np.isfinite(values).all():
        raise ValueError(f"Non-finite values in {path}")
    return values


def match(folder, count, paper):
    """Match one whole object by ordered corners, allowing renumbered vertices."""
    n, m = count["vert"], count["tri"]
    xyz = array(folder, "vert", "<f8", (n, 3))
    tri = array(folder, "tri", "<u8", (m, 3))
    uv = array(folder, "uv", "<f4", (m, 3, 2))
    obj = array(folder, "object_vert", "<u4", (n,))
    p, f, g = paper["p"], paper["f"], paper["g"]
    if (f.dtype.kind not in "iu" or f.ndim != 2 or f.shape[1] != 3 or
            p.shape != (len(g), 3) or g.ndim != 1 or not len(f) or
            f.min() < 0 or f.max() >= len(p) or tri.max() >= n or
            not (g[f] == g[f[:, :1]]).all()):
        raise ValueError("Expected triangles with a single panel label per face")
    matches = []
    for number in np.unique(obj):
        faces = (obj[tri] == number).all(axis=1)
        dst = tri[faces]
        if dst.shape != f.shape or not np.array_equal(xyz[dst], p[f]):
            continue
        order = np.full(len(p), -1, dtype=int)
        order[f] = dst
        if (not np.array_equal(order[f], dst) or
                not np.array_equal(np.sort(order), np.flatnonzero(obj == number))):
            continue
        for key in ("uv", "cut"):
            if key in paper:
                coords = paper[key].astype("<f4")
                if coords.shape == (len(p), 2) and np.array_equal(coords[f], uv[faces]):
                    matches.append((faces, order, f, g, coords.astype(float) * 1000, key))
                    break
    if len(matches) != 1:
        raise ValueError("Need one matching initial mesh, face order and material map")
    return matches[0]


def bounds(points):
    return np.round([points.min(axis=0), points.max(axis=0)], 3).tolist()


def audit(session, archive, sheet=None):
    info = tomllib.loads((session / "info.toml").read_text())
    count = info["count"]
    folder = session / "bin"
    with np.load(archive, allow_pickle=False) as paper:
        faces, order, f, g, uv, key = match(folder, count, paper)
    fields = {name: array(folder / "param", name, "<f4", (count["tri"],))[faces]
              for name in ("tri-bend", "tri-bend-warp", "tri-bend-weft")
              if (folder / "param" / (name + ".bin")).exists()}
    bend = fields["tri-bend"]
    params = tomllib.loads((session / "param.toml").read_text())["param"]
    frame = params["frames"]
    output = session / "output"
    def saved(index):
        if (output / f"vert_{index}.bin").exists():
            return array(output, f"vert_{index}", "<f4", (count["vert"], 3))

    last = saved(frame)
    report = dict(material=key, planned_seconds=frame / params["fps"],
                  saved_final_frame=frame if last is not None else None, pins=[], panels=[])
    pins = {}
    for i in range(count["pin_block"]):
        name = f"pin-{i}"
        block = info[name]
        ids = array(folder, f"pin-ind-{i}", "<u8", (block["pin"],))
        if np.any(ids >= count["vert"]) or len(np.unique(ids)) != len(ids):
            raise ValueError(f"Invalid indices in {name}")
        mask = np.isin(order, ids)
        if not mask.any():
            continue
        if mask.sum() != len(ids):
            raise ValueError(f"{name} spans objects")
        ops = [info[f"{name}-op-{j}"] for j in range(block["operation_count"])]
        row = dict(group=name, points=len(ids), pull=block["pull"],
                   release_s=block.get("unpin_time"), operations=ops)
        if len(ops) == 1 and ops[0]["type"] == "move_to":
            target = array(folder, f"{name}-op-0", "<f8", (len(ids), 3))
            samples = {frame}
            if row["release_s"] is not None:
                first = math.ceil(row["release_s"] * params["fps"])
                samples.update(range(max(0, first-1), min(frame+1, first+2)))
            row["distance_to_destination_mm"] = []
            for index in sorted(samples):
                xyz = last if index == frame else saved(index)
                if xyz is not None:
                    gap = np.linalg.norm(xyz[ids] - target, axis=1) * 1000
                    row["distance_to_destination_mm"].append(dict(
                        frame=index, seconds=index / params["fps"],
                        median=round(float(np.median(gap)), 3), maximum=round(float(gap.max()), 3)))
        pins[name] = mask
        report["pins"].append(row)
    cards = []
    for group in np.unique(g):
        vertices = g == group
        selected = vertices[f[:, 0]]
        xy = uv[f[selected]]
        centres = xy.mean(axis=1)
        row = dict(panel=str(group), uv_mm=bounds(uv[vertices]), pins={}, fields={})
        for name, mask in pins.items():
            points = uv[vertices & mask]
            if len(points):
                row["pins"][name] = dict(points=len(points), uv_mm=bounds(points))
        for name, values in fields.items():
            v = values[selected]
            field = dict(low=float(v.min()), high=float(v.max()))
            if v.min() < v.max():
                field["above_min_centres_mm"] = bounds(centres[v > v.min()])
                field["peak_centres_mm"] = bounds(centres[v == v.max()])
            row["fields"][name] = field
        report["panels"].append(row)
        if sheet:
            cards.append(panel_map(row, xy, bend[selected], uv, vertices, pins))
    if sheet:
        with sheet.open("x", encoding="utf-8") as page:
            page.write(HEADER)
            for pin in report["pins"]:
                release = pin["release_s"]
                label = "no release scheduled" if release is None else f"release at {release:g} s"
                ops = pin["operations"]
                if len(ops) == 1 and ops[0]["type"] == "move_to":
                    label = f'target stops at {ops[0]["t_end"]:g} s · {label}'
                page.write(f'<p>{pin["group"]} · {pin["points"]} points · pull {pin["pull"]:g} · {label}</p>')
            page.write("<main>" + "".join(cards) + "</main>")
    return report


HEADER = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width">
<title>Cloth supports</title><style>
body{margin:1em auto;padding:0 1em;max-width:56em;font:16px system-ui;color:#172b42}
main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,20em),1fr));gap:1em}
svg{width:100%;height:55vh;background:#f4f7f9}h2{font-size:1.1em}
</style><h1>Cloth supports</h1>Flat material, U right and V up. Darker blue means
higher bend within each panel. Orange dots mark scheduled pins, including released ones.
"""


def panel_map(row, xy, values, uv, vertices, pins):
    (u, v), (right, top) = row["uv_mm"]
    low, high = float(values.min()), float(values.max())
    title = escape(row["panel"])
    parts = [f'<section><h2>{title} · bend {low:g} – {high:g}</h2>',
             f'<svg viewBox="{u-10} {-top-10} {right-u+20} {top-v+20}"><g transform="scale(1,-1)">']
    level = np.zeros(len(values), int) if low == high else np.rint((values-low)/(high-low)*7).astype(int)
    for k in np.unique(level):
        commands = "".join("M%.2f %.2f %.2f %.2f %.2f %.2fZ" % tuple(t.ravel()) for t in xy[level == k])
        parts.append(f'<path fill="hsl(209,57%,{84-8*k}%)" stroke="currentColor" '
                     f'color="hsl(209,57%,{84-8*k}%)" stroke-width=".6" d="{commands}"/>')
    for mask in pins.values():
        points = uv[mask & vertices]
        parts.extend(f'<circle fill="#d94800" cx="{x}" cy="{y}" r="4"/>' for x, y in points)
    parts.append('</g></svg>')
    for name, pin in row["pins"].items():
        (x, y), (a, b) = pin["uv_mm"]
        parts.append(f'<p>{name} · {pin["points"]} points<br>U {x:g}…{a:g} mm · V {y:g}…{b:g} mm</p>')
    return "".join(parts) + "</section>"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("session", type=Path)
    cli.add_argument("paper", type=Path, help="initial panel NPZ")
    cli.add_argument("--map", type=Path, help="new offline HTML map")
    args = cli.parse_args()
    try:
        print(json.dumps(audit(args.session, args.paper, args.map), indent=2, allow_nan=False))
    except (OSError, KeyError, ValueError) as error:
        cli.error(str(error))
