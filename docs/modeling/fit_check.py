"""Compare held fittings and locate skin and clothing layers in motion."""
import argparse
import hashlib
from html import escape
from itertools import combinations
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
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


def png_size(path):
    with path.open('rb') as f:
        header = f.read(24)
    if len(header) < 24 or not header.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'):
        raise ValueError(f"Focus areas require PNG images: {path}")
    return struct.unpack('>II', header[16:24])


def picture(path, url, text, box, *, locate=False):
    if not box:
        return f'<img loading="lazy" src="{url}" alt="{text}">'
    width, height = png_size(path)
    x, y, w, h = box
    if x+w > width or y+h > height:
        raise ValueError(f"Focus area outside {path}")
    bounds = f'0 0 {width} {height}' if locate else f'{x} {y} {w} {h}'
    mark = (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" '
            'stroke="#ffb632" stroke-width="2" vector-effect="non-scaling-stroke"/>') if locate else ''
    return (f'<svg viewBox="{bounds}" role="img" aria-label="{text}">'
            f'<image width="{width}" height="{height}" href="{url}"/>{mark}</svg>')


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

    def panel(label, cards, *, locate_first=False):
        html.append(f'<h2>{escape(label)}</h2><section>')
        for i, (title, path, box) in enumerate(cards):
            url = quote(Path(os.path.relpath(path, dest)).as_posix())
            text = escape(title)
            html.append(f'<figure><figcaption>{text}</figcaption><a href="{url}">'
                        f'{picture(path, url, text, box, locate=locate_first and i == 0)}</a></figure>')
        html.append('</section>')

    def view(role, key, box=None):
        folder, snap = versions[role]
        return f'{role} · {folder.name}', folder/snap['views'][key][0], box

    for question, spec in args.concern or [('Whole figure', next(iter(current)))]:
        key, box = detail(spec)
        outgoing = view('Outgoing', key, box)
        if box and 'Last shown' in versions:
            seen = view('Last shown', key, box)
            if png_size(seen[1]) != png_size(outgoing[1]):
                raise ValueError(f"Unmatched focus image dimensions for {key}")
            panel(question, [seen, ('Design', design, None), seen, outgoing], locate_first=True)
        else:
            panel(question, [('Design', design, None), outgoing])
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


def mark_layer(shader, layer):
    """Use the v13 player's own cloth split, before its lighting and stitching."""
    target = '    let ju_trouser = material_in == 0u && !folded_jacket;\n'
    if shader.count(target) != 1 or 'return vec4f(1.,.0,.08,1.);' in shader:
        raise ValueError("Expected one unmarked v13 trouser/jacket split")
    condition = {'trousers': 'ju_trouser', 'jacket': 'folded_jacket'}[layer]
    return shader.replace(target, target + '    if ' + condition + ' {return vec4f(1.,.0,.08,1.);}\n')


def tagged_shader(source, layer=None):
    """Instrument the final v13 material output without changing the wearer's geometry."""
    shader = source.read_text(encoding='utf8')
    target = '@@ to\n    return fighter_shade(v,outside_face,visibility,true);\n'
    if shader.count(target) != 1 or 'v.toe_rest.y>.99' in shader:
        raise ValueError("Expected one unmarked fighter output in the lighting substitution")
    replacement = """@@ to
    let shown = fighter_shade(v,outside_face,visibility,true);
    return select(shown,vec4f(1.,0.,.9,1.),u32(v.albedo.w+.5)==1u);
"""
    if layer:
        shader = mark_layer(shader, layer)
    return shader.replace(target, replacement)


def check_substitutions(log, source, shaders):
    """Check one run against its planned, single-use edits in file order."""
    report = log.read_text(encoding='utf8')
    headers = [line for line in report.splitlines() if 'THREE_SEN_PERF_SUB:' in line]
    if headers != [f'perf: THREE_SEN_PERF_SUB: {len(shaders)} substitutions from {source}']:
        raise ValueError(f"Expected one load of {source} with {len(shaders)} edits. Got {headers}")
    expected = {f'perf: substitution {i} applied 1 times to the {shader} shader'
                for i, shader in enumerate(shaders)}
    for line in report.splitlines():
        if line.startswith('perf: substitution '):
            if line not in expected:
                raise ValueError(f"Unexpected or repeated edit: {line}")
            expected.remove(line)
    if expected:
        raise ValueError("Missing edits: " + ", ".join(sorted(expected)))


def capture_log(clip, path, substitution, frames):
    log = (path or clip.with_suffix('.log')).read_text(encoding='utf8')
    tags = re.findall(r'^perf: THREE_SEN_PERF_SUB: \d+ substitutions from (.+)$', log, re.M)
    videos = re.findall(r'^video: (\d+) pictures to (.+) \([^)]+\)$', log, re.M)
    if len(tags) != 1 or not substitution.samefile(tags[0]):
        raise ValueError(f"Player log does not identify {substitution}")
    if len(videos) != 1 or int(videos[0][0]) != frames or not clip.samefile(videos[0][1]):
        raise ValueError("Player log does not match clip and expected length")
    return log


def camera_trace(clip, frames):
    lines = clip.with_suffix('.cam').read_text(encoding='utf8').splitlines()
    header = lines[0].split() if lines else []
    if (len(lines) - 1 not in (frames, frames + 1) or header[:1] != ['tick']
            or header.count('clock_ns') != 1 or 'pre.eye.x' not in header):
        raise ValueError(f"Missing or incomplete camera trace for {clip}")
    # The two captures ran at different wall times. Compare all simulation fields.
    return header, [tuple(v for k, v in zip(header, line.split(), strict=True) if k != 'clock_ns')
                    for line in lines[1:]]


def mesh_bones(mesh):
    """The named bone indices and rest heads of the actual v13 pack."""
    result = {}
    with mesh.open('rb') as f:
        magic, version, _, count = struct.unpack('<4sIII', f.read(16))
        if (magic, version) != (b'3SNM', 13) or not 1 <= count <= 48:
            raise ValueError("Expected a v13 fighter mesh")
        for i in range(count):
            name = f.read(struct.unpack('B', f.read(1))[0]).decode()
            _, kind, *point = struct.unpack('<BB6f', f.read(26))
            if kind > 3 or name in result or not all(map(math.isfinite, point)):
                raise ValueError(f"Invalid bone {name}")
            size = (20, 8, 5, 16)[kind]
            if len(f.read(size)) != size:
                raise ValueError(f"Incomplete bone {name}")
            result[name] = (i, point[:3])
    return result


def bone_tag(source, mesh, name):
    """Show strong skin weights on a separate v13 diagnostic pass."""
    bones = mesh_bones(mesh)
    if name not in bones:
        raise ValueError(f"No bone {name} in the supplied mesh")
    index = bones[name][0]
    shader = source.read_text(encoding='utf8')
    # Carry the interpolated weight to the fragment shader on skin only.
    # Leave the projected position and the other materials alone.
    rest = ('        vec3f(select(abs(position.x),position.x,extra.y==0u || '
            '(extra.y==1u && vertex>=g.hand_runs.x)), select(-position.y,blocked,coatOnly), '
            'select(position.z,tailorZ,coatOnly)) * 1000.0')
    shade = '    let material_in = u32(v.albedo.w + 0.5);'
    call = '    return fighter_shade(v,outside_face,visibility,true);'
    markers = [line.rstrip() for line in shader.splitlines() if line.startswith('@@ ')]
    count = markers.count('@@ end')
    if (not count or markers != ['@@ from', '@@ to', '@@ end'] * count
            or not shader.rstrip().endswith('@@ end') or shade in shader
            or 'vec4f(1.,0.,.9,1.)' in shader or 'v.toe_rest.y>.99' in shader):
        raise ValueError("Use the ordinary movement substitution without material tags")
    weight = f'dot(weights,select(vec4f(0.),vec4f(1.),bones==vec4u({index}u)))'
    hand = name in ('hand_l', 'hand_r')
    region = 'select(0.,1.,vertex>=g.hand_runs.x)' if hand else '0.'
    vertex = f'        select({rest.lstrip()},vec3f({region},{weight},0.),extra.y==1u),'
    if hand:
        colour = """        if v.toe_rest.x>.99 {return select(vec4f(0.,1.,1.,1.),vec4f(0.,1.,0.,1.),v.toe_rest.y>.99);}
        return vec4f(1.,0.,.9,1.);"""
    else:
        colour = '        return select(vec4f(1.,0.,1.,1.),vec4f(0.,1.,0.,1.),v.toe_rest.y>.99);'

    # Older movement files supply these lines themselves. Edit only the two
    # replacement bodies, keeping their original indices for the replay log.
    if rest in shader or call in shader:
        targets = (f'@@ to\n{rest},\n@@ end', f'@@ to\n{call}\n')
        if (shader.count(rest) != 1 or shader.count(call) != 1
                or any(shader.count(t) != 1 for t in targets)):
            raise ValueError("Expected one unmarked vertex and fighter output replacement")
        # The stage pass ("hills") draws the lit fighter. Its edit can
        # precede the scene vertex edit and need not be adjacent to it.
        edits = [(shader[:shader.index(t)].count('\n@@ end'), label)
                 for t, label in zip(targets, ('scene', 'hills'))]
        fragment = f'    if u32(v.albedo.w+.5)==1u {{\n{colour}\n    }}\n{call}'
        return shader.replace(rest + ',', vertex).replace(call, fragment), edits

    return shader.rstrip() + f"""
@@ from
{rest},
@@ to
{vertex}
@@ end
@@ from
{shade}
@@ to
{shade}
    if material_in==1u {{
{colour}
    }}
@@ end
""", [(count, 'scene'), (count + 1, 'scene')]


def verify_bone_tag(tagged, edits, dest, log):
    """The player can finish normally even if it ignored a substitution."""
    if dest.read_bytes() != tagged.encode('utf8'):
        raise ValueError("The tag does not match this movement file and bone")
    report = log.read_text(encoding='utf8')
    count = sum(line.rstrip() == '@@ end' for line in tagged.splitlines())
    tags = re.findall(r'^perf: THREE_SEN_PERF_SUB: (\d+) substitutions from (.+)$', report, re.M)
    if (len(tags) != 1 or report.count('THREE_SEN_PERF_SUB:') != 1
            or int(tags[0][0]) != count or not dest.samefile(tags[0][1])):
        raise ValueError("Player log does not identify the bone tag")
    matches = re.findall(r'^perf: substitution (\d+) applied (\d+) times to the (.+) shader$', report, re.M)
    for index, label in edits:
        if [(n, target) for i, n, target in matches if int(i) == index] != [('1', label)]:
            raise ValueError(f"Bone substitution {index} must apply exactly once to the {label} shader")


def stance_joints(mesh):
    """Rest heads for the v13 player's column-major skinning matrices."""
    names = {'pelvis', 'chest', 'head', 'hand_l', 'hand_r', 'foot_l', 'foot_r'}
    result = {name: (11 + 16*i, (*point, 1.))
              for name, (i, point) in mesh_bones(mesh).items() if name in names}
    if names - result.keys():
        raise ValueError("Missing stance joints")
    return result


def stance_trace(path, joints):
    """Read a short 120 Hz v13 capture, including the initial state at g0."""
    if path.suffix != '.fit':
        raise ValueError("Expected a .fit trace")
    players = ([], [])
    with path.open() as f:
        for i, line in enumerate(f):
            row = list(map(float, line.split()))
            if (len(row) != 787 or row[:2] != [i//2, i%2 + 1] or
                    row[9:11] != [48, 8] or not all(map(math.isfinite, row))):
                raise ValueError(f"Invalid v13 fit row {i+1} in {path}")
            players[i%2].append({
                name: tuple(1000 * math.fsum(row[start + 4*k + axis] * v
                                           for k, v in enumerate(point)) for axis in range(3))
                for name, (start, point) in joints.items()})
    frames = len(players[0]) - 1
    header, rows = camera_trace(path, frames)
    if (header[:10] != 'tick live a1 t1 a2 t2 p1.x p1.y p2.x p2.y'.split()
            or frames < 1 or len(rows) != frames + 1 or len(players[1]) != len(rows)
            or any(int(row[0]) != i or int(row[1]) != i
                   or not all(math.isfinite(float(row[j])) for j in (3, 5, 6, 7, 8, 9))
                   for i, row in enumerate(rows))):
        raise ValueError(f"Expected matching camera and fit ticks from zero for {path}")
    # Camera following can differ slightly. Match action clocks and floor
    # positions for the world-space comparison, not the projection.
    return [r[:10] for r in rows], players


def stance(args):
    joints = stance_joints(args.mesh)
    clock, trial = stance_trace(args.fit, joints)
    if args.breath is not None:
        # Tick zero precedes the first recorded picture.
        if (not math.isfinite(args.breath) or args.breath <= 0
                or len(clock)-2 < 120 * max(.5, args.breath)
                or any(r[2] != 'Stand' or r[4] != 'Stand' for r in clock)):
            raise ValueError("Need an uninterrupted idle covering the longer breath")
        for seat, points in enumerate(trial, 1):
            for label, end in [('opening', 60), ('full', len(points)-1)]:
                spans = []
                for name in ('head', 'pelvis', 'hand_l', 'hand_r'):
                    pairs = combinations((p[name] for p in points[1:end+1]), 2)
                    span = max(math.dist(a, b) for a, b in pairs)
                    spans.append(f"{name} {span:.2f}")
                print(f"P{seat} {label} g1-{end} span mm", *spans)
        return 0

    prior, control = stance_trace(args.before, joints)
    if clock != prior:
        raise ValueError("Match action clocks, seats and ground positions before comparing guards")
    findings = []
    for seat, (old, new) in enumerate(zip(control, trial), 1):
        actions = [r[2*seat] for r in clock]
        g = 1 + max((i for i, act in enumerate(actions) if act != 'Stand'), default=-1)
        if not g:
            print(f"P{seat} stood throughout, no return")
            continue
        if g < 4 or g+6 > len(clock):
            raise ValueError(f"P{seat} needs the approach and six ticks back in Stand")
        # A changed joint may still follow the old movement until Stand.
        # Compare to the other take, even if recovery was already fast.
        for name in joints:
            gap = [math.dist(old[i][name], new[i][name]) for i in range(g-3, g+6)]
            late = round(max(gap[:3]), 1) == 0 and round(max(gap[3:]), 1) > 0
            if late or name == 'head':
                peaks = [max(math.dist(points[i-1][name], points[i][name]) for i in range(g, g+6))
                         for points in (old, new)]
                cue = " CHECK late divergence" if late else ""
                print(f"P{seat} {actions[g-1]} to Stand g{g}-{g+5} {name}",
                      f"gap mm from g{g-1}", *(f"{d:.1f}" for d in gap[2:]),
                      f"peak mm/tick {peaks[0]:.2f} -> {peaks[1]:.2f}{cue}")
            findings.append(late)
    if not findings:
        raise ValueError("No return to compare")
    return 3 if any(findings) else 0


def check_capture(args):
    if args.frames < 1 or not args.clip.is_file():
        raise ValueError("Expected a local clip and a positive replay length")
    if bool(args.layer) != bool(args.ordinary) or (args.layer_witness and not args.layer):
        raise ValueError("Use --layer and --ordinary together for a cloth comparison")
    if args.tag.read_text(encoding='utf8') != tagged_shader(args.source, args.layer):
        raise ValueError("Wrong diagnostic for this source. Regenerate with skin-tag")
    log = capture_log(args.clip, args.log, args.tag, args.frames)
    if args.layer:
        original = capture_log(args.ordinary, None, args.source, args.frames)
        for prefix in ('private guard.cast ', 'private fall.dat ', 'private reach.dat ', 'pass draws '):
            a, b = ([s for s in text.splitlines() if s.startswith(prefix)] for text in (original, log))
            if len(a) != 1 or a != b:
                raise ValueError(f"Missing or unmatched player input: {prefix.strip()}")
        pose = args.clip.with_suffix('.fit')
        if not pose.stat().st_size or digest(pose) != digest(args.ordinary.with_suffix('.fit')):
            raise ValueError("Missing or unmatched pose traces")
        if camera_trace(args.clip, args.frames) != camera_trace(args.ordinary, args.frames):
            raise ValueError("Unmatched camera traces")


def cloth_mask(cv2, b, g, r, ordinary):
    """Reject reds already present in the HUD, scenery or normal costume."""
    red = (cv2.subtract(r, g) > 138) & (cv2.subtract(r, b) > 138) & (r > 165)
    base_b, base_g, base_r = cv2.split(ordinary)
    return red & ((cv2.absdiff(g, base_g) > 35) | (cv2.absdiff(b, base_b) > 35) |
                  (cv2.absdiff(r, base_r) > 35))


def patch_stats(cv2, mask):
    if not mask.any():
        return []
    return cv2.connectedComponentsWithStats(mask.astype('uint8'))[2][1:].tolist()


def at_pixel(mask, witness):
    _, x, y = witness
    return 0 <= x < mask.shape[1] and 0 <= y < mask.shape[0] and mask[y, x]


def skin_scan(args):
    """Stream every connected patch, including small ones beside larger exposed areas."""
    try:
        import cv2
    except ImportError as exc:
        raise ValueError("skin-scan requires OpenCV with FFmpeg support") from exc
    check_capture(args)
    cv2.setNumThreads(1)
    cap = other = None
    marked = layer_frames = 0
    found = layer_found = False
    try:
        cap = cv2.VideoCapture(str(args.clip), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
        if not cap.isOpened():
            raise ValueError(f"Cannot open {args.clip}")
        if args.layer:
            other = cv2.VideoCapture(str(args.ordinary), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
            if not other.isOpened() or other.get(cv2.CAP_PROP_FPS) != cap.get(cv2.CAP_PROP_FPS):
                raise ValueError("Missing or unmatched ordinary video")
        for tick in range(1, args.frames + 1):
            ok, frame = cap.read()
            if not ok:
                raise ValueError(f"Missing picture {tick} of {args.frames}")
            if tick == 1:
                height, width = frame.shape[:2]
                header = dict(clip=str(args.clip), width=width, height=height, source=digest(args.source),
                              tag=digest(args.tag), expected=args.frames, exclusions=[])
                if args.layer:
                    header.update(layer=args.layer, ordinary=str(args.ordinary))
                print(json.dumps(header))
            if frame.shape[:2] != (height, width):
                raise ValueError(f"Picture size changed at {tick}")
            # Allow colour loss around the magenta tag in a subsampled movie.
            b, g, r = cv2.split(frame)
            mask = (cv2.subtract(r, g) > 92) & (cv2.subtract(b, g) > 85) & (b > 143)
            if args.witness and tick == args.witness[0]:
                found = at_pixel(mask, args.witness)
            row = dict(picture=tick, patches=patch_stats(cv2, mask))
            marked += bool(row['patches'])
            if args.layer:
                ok, original = other.read()
                if not ok or original.shape != frame.shape:
                    raise ValueError(f"Missing or mismatched ordinary picture {tick}")
                cloth = cloth_mask(cv2, b, g, r, original)
                if args.layer_witness and tick == args.layer_witness[0]:
                    layer_found = at_pixel(cloth, args.layer_witness)
                row['layer_patches'] = patch_stats(cv2, cloth)
                layer_frames += bool(row['layer_patches'])
            if row['patches'] or row.get('layer_patches'):
                print(json.dumps(row))
        if cap.grab() or (other is not None and other.grab()):
            raise ValueError(f"More than {args.frames} pictures")
    except cv2.error as exc:
        raise ValueError(f"Video scan failed: {exc}") from exc
    finally:
        for video in (cap, other):
            if video is not None:
                video.release()
    if not marked:
        raise ValueError("No skin tags detected. Check the material and capture")
    if args.witness and not found:
        raise ValueError("Missed the known exposure in the control")
    summary = dict(scanned=args.frames, marked=marked, witness=args.witness)
    if args.layer:
        if not layer_frames or (args.layer_witness and not layer_found):
            raise ValueError(f"Missing {args.layer} tags or missed the layer witness")
        summary.update(layer_frames=layer_frames, layer_witness=args.layer_witness)
    print(json.dumps(summary))


def raw_frames(argv, stream):
    """Read the player's pre-encode pipe. Only the two child processes see this encoder."""
    if (len(argv) < 15 or argv[:7] != ['-nostdin', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt']
            or argv[7] not in ('bgra', 'rgba')
            or argv[8:14] != ['-s', '1920x1080', '-framerate', '120', '-i', '-']):
        raise ValueError("Expected raw four-channel 1080p at 120 Hz")
    with Path(argv[-1]).open('x', encoding='ascii') as out:
        print('1920x1080', argv[7], file=out)
        size = 1920 * 1080 * 4
        i = 0
        while data := stream.read(size):
            if len(data) != size:
                raise ValueError("Partial raw picture")
            i += 1
            print(i, hashlib.sha256(data).hexdigest(), file=out)


def picture_trace(path, frames):
    log = path.with_suffix('.log').read_text()
    gpu = re.findall(r'^gpu: (.+)$', log, re.M)
    if (len(gpu) != 1 or 'display: none (headless); 120 fps' not in log
            or 'THREE_SEN_PERF_SUB' in log
            or re.findall(r'^video: (\d+) pictures to (.+) \(.+\)$', log, re.M) != [(str(frames), str(path))]
            or re.findall(r'^exited at tick (\d+);', log, re.M) != [str(frames)]):
        raise ValueError(f"Unconfirmed replay in {path.with_suffix('.log')}")
    header, *rows = path.read_text(encoding='ascii').splitlines()
    if (header not in ('1920x1080 bgra', '1920x1080 rgba') or len(rows) != frames
            or not all(re.fullmatch(f'{i} [a-f0-9]{{64}}', row) for i, row in enumerate(rows, 1))):
        raise ValueError(f"Invalid or incomplete picture sequence in {path}")
    return (gpu[0], header), rows


def replay_inputs(players, pack, replay, dev):
    files = [*players, replay]
    files.extend(pack/name for name in ('fighter.mesh', 'folds_rest.tex', 'folds_bent.tex',
                                        'guard.cast', 'digit-mask.bin', 'reach.dat', 'fall.dat'))
    if dev:
        assets = dev/'assets'
        if not (assets/'fighter/poses/guard.json').is_file():
            raise ValueError("Expected a motion directory with assets/fighter/poses/guard.json")
        for p in sorted(assets.rglob('*')):
            if p.is_dir() and p.is_symlink():
                raise ValueError(f"Cannot track a linked subdirectory: {p}")
            if not p.is_dir():
                files.append(p)
    return {str(p): digest(p) for p in files}


def replay_pixels(args):
    """Compare two regular v13 builds on one fixed input, independently of timings."""
    card = os.environ.get('SLOT_GPU_CARD')
    if not card or os.environ.get('SLOT_GPU_HELD') != card:
        raise ValueError("Run pixels under a slot GPU grant")
    if os.environ.get('THREE_SEN_PERF_SUB') or os.environ.get('THREE_SEN_PERF_SKIP'):
        raise ValueError("Use regular builds without performance overrides")
    if args.frames < 1:
        raise ValueError("Supply the expected number of pictures")
    players = [p.resolve(strict=True) for p in (args.before, args.after)]
    pack, replay = args.pack.resolve(strict=True), args.input.resolve(strict=True)
    mesh_bones(pack/'fighter.mesh')
    dev = args.dev.resolve(strict=True) if args.dev else None
    out = args.out.resolve()
    common = ['--mesh', str(pack), '--headless', '--gpu', card, '--no-title', '--no-links',
              '--fps', '120', '--size', '1920x1080', '--replay', str(replay),
              '--press', f'{args.frames}:Quit']
    if dev:
        common.extend(['--dev', str(dev)])
    settings = {}
    if args.stage != 'default':
        settings['THREE_SEN_STAGE'] = args.stage
    if args.view:
        vector(args.view, 6)
        settings['THREE_SEN_VIEW'] = ','.join(map(str, args.view))
    inputs = replay_inputs(players, pack, replay, dev)
    if inputs[str(players[0])] == inputs[str(players[1])]:
        raise ValueError("Use two different builds")
    out.mkdir()
    manifest = dict(players=list(map(str, players)), arguments=common, settings=settings,
                    stage=args.stage, substitutions=None, sha256=inputs)
    (out/'inputs.json').write_text(json.dumps(manifest, indent=2)+'\n')
    samples = []
    for label, player in zip(('before', 'after'), players):
        trace = out/(label+'.frames')
        with tempfile.TemporaryDirectory() as tmp:
            encoder = Path(tmp)/'ffmpeg'
            command = shlex.join([sys.executable, '-IB', str(Path(__file__).resolve()), '_raw'])
            encoder.write_text(f'#!/bin/sh\nexec {command} "$@"\n')
            encoder.chmod(0o700)
            env = {k: v for k, v in os.environ.items() if not k.startswith(
                ('THREE_SEN_', 'JU_', 'DISPLAY', 'WAYLAND_DISPLAY', 'XDG_'))}
            env.update(settings, PATH=tmp+os.pathsep+os.environ['PATH'], THREE_SEN_VIDEO_CODEC='libx264',
                       THREE_SEN_DEV_SOCKET=tmp+'/player', XDG_RUNTIME_DIR=tmp,
                       XDG_CONFIG_HOME=tmp, XDG_DATA_HOME=tmp, XDG_CACHE_HOME=tmp,
                       SDL_AUDIODRIVER='dummy', SDL_AUDIO_DRIVER='dummy')
            with trace.with_suffix('.log').open('x') as log:
                subprocess.run([player, *common, '--video', trace], env=env, check=True,
                               stdout=log, stderr=subprocess.STDOUT, timeout=900)
        samples.append(picture_trace(trace, args.frames))
        if replay_inputs(players, pack, replay, dev) != inputs:
            raise ValueError("Replay inputs changed during comparison")
    (setup, old), (other, new) = samples
    if setup != other:
        raise ValueError("GPU or raw format changed")
    changed = [i for i, (a, b) in enumerate(zip(old, new), 1) if a != b]
    if changed:
        print(f"DIFFERENT {len(changed)} of {args.frames} pictures. First at {changed[0]} (one-based).")
        return 3
    print(f"IDENTICAL {args.frames} pre-encode pictures on this replay. {setup[0]} {setup[1]}")
    return 0


def game_check(pack, raw, home):
    """Run the two infer1 probes independently, using the installed player throughout."""
    assets = home/'.local/share/3sen-assets'
    install = home/'.local/share/three-sen-play'
    player = install/'three-sen-game'
    revision = install/'built-commit'
    pack = pack.resolve(strict=True)
    mesh = pack/'fighter.mesh'

    def stamp(path):
        try:
            s = path.stat()
        except FileNotFoundError:
            return None
        return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns

    def inputs():
        paths = [player, mesh, pack/'folds_rest.tex', pack/'folds_bent.tex', raw]
        return revision.read_text().strip(), [stamp(p) for p in paths]

    def probe(script, *args):
        result = subprocess.run([sys.executable, '-IB', assets/script, *args],
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=50)
        print(result.stdout.rstrip())
        return result

    build, files = inputs()
    if not re.fullmatch('[0-9a-f]{40}', build):
        raise ValueError("Unknown installed build")
    print("Installed revision", build)
    for path in (mesh, pack/'folds_rest.tex', pack/'folds_bent.tex'):
        if path.is_file():
            print(path.name, digest(path))

    # A private player can match the replay even when production refuses the file.
    load_status, load_note = 2, "Loading this mesh in the installed game is unverified."
    try:
        check = probe('preview/check.py', player, pack, raw)
        rejected = re.search(r'^MISMATCH .*fighter\.mesh: version (\d+), but the game reads versions',
                             check.stdout, re.M)
        if check.returncode == 0 and re.search(r'^MATCH ', check.stdout, re.M):
            load_status, load_note = 0, "The installed game loads this mesh."
        elif check.returncode == 3 and rejected:
            load_status, load_note = 3, f"The installed game rejects mesh version {rejected[1]}."
        elif check.returncode == 3:
            load_status, load_note = 3, "The replay differs. Mesh compatibility is unverified."
    except (OSError, subprocess.SubprocessError) as exc:
        print(exc)

    count_status, count_note = 2, "The triangle comparison is unverified."
    try:
        count = probe('modeling-knowledge/fold-source/mesh_counts.py', mesh)
        source = subprocess.check_output(
            ['git', '-C', home/'projects/3sen', 'show', build+':crates/three-sen-game/src/mesh.rs'],
            text=True, timeout=10)
        limit = re.search(r'^pub const TRIANGLE_BUDGET: usize = ([0-9_]+);', source, re.M)
        if (count.returncode or not limit or 'pub const RUN_COUNT: usize = 7;' not in source
                or 'm.drawn.indices.len() / 3' not in source):
            raise ValueError("Check the count method against this build's mesh test")
        total = json.loads(count.stdout)['seven_run_triangles']
        if type(total) is not int or total <= 0:
            raise ValueError("Invalid triangle count")
        budget = int(limit[1])
        count_status = 3 if total > budget else 0
        count_note = f"The fighter uses {total:,} triangles against the game's {budget:,} limit."
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as exc:
        print(exc)

    if inputs() != (build, files):
        raise ValueError("Build, pack or replay changed during comparison")
    print(load_note, count_note)
    return 2 if 2 in (load_status, count_status) else max(load_status, count_status)


def run(args):
    if args.command == 'substitutions':
        check_substitutions(args.log, args.source, args.shaders)
        for index, shader in enumerate(args.shaders):
            print(f"{index} applied once to {shader}")
        return 0
    if args.command == 'pixels':
        return replay_pixels(args)
    if args.command == 'game':
        return game_check(args.pack, args.input, Path.home())
    if args.command == 'stance':
        return stance(args)
    if args.command in ('skin-tag', 'skin-bone'):
        if args.command == 'skin-bone':
            tagged, edits = bone_tag(args.source, args.mesh, args.bone)
        else:
            tagged = tagged_shader(args.source, args.layer)
        if args.command == 'skin-bone' and args.log:
            verify_bone_tag(tagged, edits, args.dest, args.log)
            if args.bone in ('hand_l', 'hand_r'):
                print(f"Both tags applied. Green: hand region over 99% {args.bone} weight. "
                      "Cyan: remaining hand region. Magenta: other skin.")
            else:
                print(f"Both tags applied. Green: over 99% {args.bone} weight. Magenta: other skin.")
        else:
            with args.dest.open('x', encoding='utf8', newline='\n') as out:
                out.write(tagged)
        if args.command == 'skin-bone':
            print(f"Mesh {digest(args.mesh)}")
            if not args.log:
                print("After replay, repeat with --log PLAYER_LOG to verify both substitutions.")
        print(f"Source {digest(args.source)}  Diagnostic {digest(args.dest)}")
        return 0
    if args.command == 'skin-scan':
        skin_scan(args)
        return 0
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
    subs = cmd.add_parser('substitutions', help='verify one shader match per planned edit')
    subs.add_argument('log', type=Path)
    subs.add_argument('source', help='exact path passed to THREE_SEN_PERF_SUB on the player host')
    subs.add_argument('shaders', nargs='+', help='expected shader labels in substitution file order')
    game = cmd.add_parser('game', help='check the installed 3SEN loader and triangle count on infer1')
    game.add_argument('pack', type=Path, help='exact directory supplied to --mesh')
    game.add_argument('input', type=Path, help='known working raw --replay input for the installed game')
    pixels = cmd.add_parser('pixels', help='compare two v13 players on one 1080p replay under slot')
    for name in ('before', 'after', 'pack', 'input', 'out'):
        pixels.add_argument(name, type=Path)
    pixels.add_argument('--frames', required=True, type=int)
    pixels.add_argument('--stage', required=True, choices=['default', 'starry-pass', 'lacquer-room'])
    pixels.add_argument('--dev', type=Path, help='one fixed set of motion assets for both builds')
    pixels.add_argument('--view', nargs=6, type=float, help='fixed x y z yaw pitch distance')
    guard = cmd.add_parser('stance', help='measure idle or compare final returns on v13 traces')
    guard.add_argument('fit', type=Path, help='120 Hz .fit with a sibling .cam')
    guard.add_argument('--mesh', type=Path, required=True, help='same fighter.mesh for both takes')
    kind = guard.add_mutually_exclusive_group(required=True)
    kind.add_argument('--breath', type=float, help='longer breath period in seconds, for an idle clip')
    kind.add_argument('--before', type=Path, help='same action on the old guard (.fit)')
    tag = cmd.add_parser('skin-tag', help='make a diagnostic copy of a v13 lighting substitution')
    bone = cmd.add_parser('skin-bone', help='locate skin by bone in a v13 replay')
    bone.add_argument('--mesh', type=Path, required=True, help='fighter.mesh from the fitted replay')
    bone.add_argument('--bone', required=True, help='bone name in that mesh')
    bone.add_argument('--log', type=Path, help='verify the existing diagnostic against this player log')
    for command in (tag, bone):
        command.add_argument('source', type=Path)
        command.add_argument('dest', type=Path)
    scan = cmd.add_parser('skin-scan', help='locate tagged skin, including intended openings')
    for command in (tag, scan):
        command.add_argument('--layer', choices=['trousers', 'jacket'], help='also mark this v13 cloth layer')
    scan.add_argument('--ordinary', type=Path, help='matched normal clip with .log, .cam and .fit alongside for --layer')
    scan.add_argument('--layer-witness', nargs=3, type=int, metavar=('PICTURE', 'X', 'Y'),
                      help='require tagged cloth at this point (pictures start at 1)')
    scan.add_argument('clip', type=Path)
    scan.add_argument('--source', type=Path, required=True, help='original movement substitution')
    scan.add_argument('--tag', type=Path, required=True, help='diagnostic from skin-tag')
    scan.add_argument('--log', type=Path, help='player output (default: clip with .log suffix)')
    scan.add_argument('--frames', type=int, required=True, help='expected number of recorded pictures')
    scan.add_argument('--witness', nargs=3, type=int, metavar=('PICTURE', 'X', 'Y'),
                      help='require a known exposed pixel in a failing control (pictures start at 1)')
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
    except (ValueError, KeyError, OSError, TypeError, AttributeError, struct.error, subprocess.SubprocessError) as exc:
        cli.error(f"Unchecked comparison. {exc}")


if __name__ == '__main__':
    if sys.argv[1:2] == ['_raw']:
        raw_frames(sys.argv[2:], sys.stdin.buffer)
        raise SystemExit(0)
    raise SystemExit(main())
