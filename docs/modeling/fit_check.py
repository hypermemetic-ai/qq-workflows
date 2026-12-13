"""Keep a held fitting as seen and compare the actual outgoing version offline."""
import argparse
import hashlib
from html import escape
import json
import math
import os
from pathlib import Path
import shutil
import struct
from urllib.parse import quote


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result or not key.strip():
            raise ValueError(f"Duplicate or blank name {key!r}")
        result[key] = value
    return result


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def vector(v, length):
    if (not isinstance(v, list) or len(v) != length or
            any(type(x) not in (float, int) or not math.isfinite(x) for x in v)):
        raise ValueError(f"Expected {length} finite coordinates")


def pose_channels(pose):
    if not isinstance(pose, dict) or not pose:
        raise ValueError("Missing pose channels")
    for name, values in pose.items():
        if isinstance(values, dict):
            for child, value in pose_channels(values):
                yield f"{name}.{child}", value
        else:
            vector(values, 3)
            yield name, values


def frame(rows, tick):
    if rows['kind'] != 'game' or rows['hz'] != 120:
        raise ValueError("Expected a 120 Hz game export")
    matches = [row for row in rows['rows'] if row['tick'] == tick]
    if len(matches) != 1:
        raise ValueError(f"Need exactly one capture at tick {tick}")
    row = matches[0]
    camera = row['camera']
    if not camera:
        raise ValueError("Missing camera")
    vector(camera, len(camera))
    result = {}
    for side in 'ab':
        joints = row[side]['joints']
        for joint in ('clavicle_l', 'clavicle_r', 'pelvis'):
            vector(joints[joint], 3)
        for point in joints.values():
            vector(point, 3)
        result[side] = joints
    return camera, result


def freeze(path, dest, key):
    source = Path(path)
    ext = source.suffix.lower()
    if ext not in {'.jpg', '.jpeg', '.png', '.webp'} or not source.stat().st_size:
        raise ValueError(f"Expected a still image at {source}")
    target = dest / (key + ext)
    with source.open('rb') as f, target.open('xb') as out:
        shutil.copyfileobj(f, out)
    return target


def record(args):
    source = load(args.pose)
    if source['version'] != 2:
        raise ValueError("Expected v2 pose data")
    pose = unique(pose_channels(source['poses'][args.name]))
    camera, joints = frame(load(args.rows), args.tick)
    views = unique(args.view)
    data = dict(version=1, pose=args.name, tick=args.tick, camera=camera, channels=pose,
                joints=joints, fixed={k: digest(Path(v)) for k, v in unique(args.fixed).items()},
                inputs={k: digest(Path(v)) for k, v in unique(args.asset).items()}, views={})
    args.dest.mkdir(mode=0o700)
    for i, (key, path) in enumerate(views.items()):
        target = freeze(path, args.dest, str(i))
        data['views'][key] = [target.name, digest(target)]
    (args.dest/'fit.json').write_text(json.dumps(data, indent=2, allow_nan=False)+'\n', encoding='utf8')


def snapshot(folder):
    d = load(folder/'fit.json')
    if d['version'] != 1 or not d['views'] or not d['channels']:
        raise ValueError(f"Invalid snapshot {folder}")
    for name, expected in d['views'].values():
        if Path(name).name != name or digest(folder/name) != expected:
            raise ValueError(f"Stored picture changed in {folder}: {name}")
    return d


def changes(a, b):
    return sorted(k for k in a.keys() | b.keys() if k not in a or k not in b or a[k] != b[k])


def chest_x(points):
    return (points['clavicle_l'][0] + points['clavicle_r'][0]) / 2


def compare(old, new):
    for key in ('tick', 'camera', 'pose', 'fixed'):
        if old[key] != new[key]:
            raise ValueError(f"Unmatched {key}. Recreate the control on the same setup.")
    for key in ('channels', 'views'):
        if old[key].keys() != new[key].keys():
            raise ValueError(f"Unmatched {key}")
    delta = dict(channels=changes(old['channels'], new['channels']),
                 assets=changes(old['inputs'], new['inputs']),
                 views=changes({k: v[1] for k, v in old['views'].items()},
                               {k: v[1] for k, v in new['views'].items()}), played={})
    for side in 'ab':
        a, b = old['joints'][side], new['joints'][side]
        if a.keys() != b.keys():
            raise ValueError(f"Unmatched joint set on {side}")
        for k in changes(a, b):
            dx = b[k][0] - chest_x(b) - (a[k][0] - chest_x(a))
            delta['played'][f'{side}.{k}'] = dict(
                travel_mm=1000 * math.dist(a[k], b[k]), chest_x_mm=1000 * dx)
    return delta


def detail(spec):
    name, sep, tail = spec.rpartition('@')
    if not sep or ',' not in tail:
        return spec, None
    x, y, w, h = map(int, tail.split(','))
    if min(x, y) < 0 or min(w, h) <= 0:
        raise ValueError(f"Invalid focus area {spec}")
    return name, (x, y, w, h)


def picture(path, url, text, box):
    if not box:
        return f'<img loading="lazy" src="{url}" alt="{text}">'
    with path.open('rb') as f:
        header = f.read(24)
    if len(header) < 24 or not header.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'):
        raise ValueError(f"Focus areas require PNG images: {path}")
    width, height = struct.unpack('>II', header[16:24])
    x, y, w, h = box
    if x+w > width or y+h > height:
        raise ValueError(f"Focus area outside {path}")
    return (f'<svg viewBox="{x} {y} {w} {h}" role="img" aria-label="{text}">'
            f'<image width="{width}" height="{height}" href="{url}"/></svg>')


def review_note(results):
    if 'Reviewed' not in results:
        return 'No reviewed baseline supplied. Independent review coverage is unknown.'
    changed = results['Reviewed']['views']
    if not changed:
        return 'Recorded view files match the reviewed baseline. This covers only the supplied views.'
    return ('View files changed since review · ' + ', '.join(changed) +
            '. If the look could change a judgment, get a focused independent check on the replacement.')


def sheet(args, versions, results):
    dest = args.sheet
    current = versions['Outgoing'][1]['views']
    for *_, spec in args.concern + args.strength:
        key, _ = detail(spec)
        if key not in current:
            raise ValueError(f"Missing view {key}")
    dest.mkdir(mode=0o700)
    design = freeze(args.design, dest, 'design')
    html = ['''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fitting comparison</title><style>
body{background:#14191e;color:#e4e9ec;font:16px/1.5 system-ui;max-width:1150px;margin:auto;padding:16px}
section{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
figure{margin:0}img,svg{width:100%;max-height:68vh;object-fit:contain;background:#0b0e11}
figcaption{color:#dfc096;padding:6px 0;overflow-wrap:anywhere;font-size:14px}
h1{font-size:1.35rem;margin:0}h2{font-size:1.1rem;margin-bottom:4px}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:14px}a{color:inherit}
</style><h1>Fitting comparison</h1>Open any detail for the full frame.''']
    changed = results.get('Reviewed', {}).get('views', [])
    html.append('<p>'+escape(review_note(results))+'</p>')
    if changed:
        html.append('<a href="#since-review">Compare the reviewed and outgoing figures</a>')

    def panel(label, cards):
        html.append(f'<h2>{escape(label)}</h2><section>')
        for title, path, box in cards:
            url = quote(Path(os.path.relpath(path, dest)).as_posix())
            text = escape(title)
            html.append(f'<figure><figcaption>{text}</figcaption><a href="{url}">'
                        f'{picture(path, url, text, box)}</a></figure>')
        html.append('</section>')

    def view(role, key, box=None):
        folder, snap = versions[role]
        return f'{role} · {folder.name}', folder/snap['views'][key][0], box

    for question, spec in args.concern or [('Whole figure', next(iter(current)))]:
        panel(question, [('Design', design, None), view('Outgoing', *detail(spec))])
    for i, (label, previous, spec) in enumerate(args.strength):
        path, box = detail(previous)
        panel(label, [('Earlier detail', freeze(path, dest, f'prior{i}'), box),
                      view('Outgoing', *detail(spec))])
    if changed:
        html.append('<h2 id="since-review">Changed since review</h2>')
        for key in changed:
            panel(key, [view('Reviewed', key), view('Outgoing', key)])
            for label, *_, spec in args.concern + args.strength:
                focus, box = detail(spec)
                if focus == key and box:
                    panel(label, [view('Reviewed', key, box), view('Outgoing', key, box)])
    for key in current:
        pairs = []
        for role in results:
            if role == 'Reviewed' and key in changed:
                continue
            pairs.extend((view(role, key), view('Outgoing', key)))
        if pairs:
            panel(key, pairs)
    html.append('<h2>What changed</h2><p>Played distances are in world space. Chest X is the signed change along world X relative to the midpoint of the clavicles. A match cannot judge the fit.</p>')
    html.append('<pre>'+escape(summary(results))+'</pre>')
    (dest/'index.html').write_text('\n'.join(html), encoding='utf8')
    (dest/'changes.json').write_text(json.dumps(results, indent=2, allow_nan=False)+'\n', encoding='utf8')


def summary(results):
    lines = []
    for role, delta in results.items():
        lines.append(f"Outgoing compared with {role}")
        for name in ('channels', 'assets', 'views'):
            lines.append(f"Changed {name}  " + (', '.join(delta[name]) or 'none'))
        if not delta['played']:
            lines.append('Played joint positions match')
        for joint, v in delta['played'].items():
            lines.append(f"{joint}  distance {v['travel_mm']:.2f} mm  chest X {v['chest_x_mm']:+.2f} mm")
    return '\n'.join(lines)


def run(args):
    if args.command == 'record':
        record(args)
        return 0
    if not args.seen and not args.reviewed:
        raise ValueError("Supply --seen or --reviewed")
    roles = [('Last shown', args.seen), ('Reviewed', args.reviewed), ('Outgoing', args.outgoing)]
    versions = {role: (path, snapshot(path)) for role, path in roles if path}
    outgoing = versions['Outgoing'][1]
    results = {role: compare(data, outgoing)
               for role, (_, data) in versions.items() if role != 'Outgoing'}
    sheet(args, versions, results)
    print(review_note(results))
    print(summary(results))
    print(args.sheet/'index.html')
    return 3 if any(any(d.values()) for d in results.values()) else 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmd = cli.add_subparsers(dest='command', required=True)
    add = cmd.add_parser('record', help='save a new snapshot')
    add.add_argument('dest', type=Path)
    add.add_argument('--pose', type=Path, required=True)
    add.add_argument('--name', default='guard')
    add.add_argument('--rows', type=Path, required=True)
    add.add_argument('--tick', type=int, required=True)
    for option in ('view', 'asset', 'fixed'):
        add.add_argument('--'+option, nargs=2, action='append', metavar=('LABEL','FILE'),
                         default=[], required=option=='view')
    show = cmd.add_parser('compare', help='make a new local comparison folder')
    show.add_argument('outgoing', type=Path)
    for option in ('seen', 'reviewed', 'design', 'sheet'):
        show.add_argument('--'+option, type=Path, required=option in ('design','sheet'))
    show.add_argument('--concern', nargs=2, action='append', metavar=('QUESTION','VIEW'), default=[])
    show.add_argument('--strength', nargs=3, action='append', metavar=('LABEL','EARLIER','VIEW'), default=[])
    try:
        return run(cli.parse_args())
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as exc:
        cli.error(f"Unchecked comparison. {exc}")


if __name__ == '__main__':
    raise SystemExit(main())
