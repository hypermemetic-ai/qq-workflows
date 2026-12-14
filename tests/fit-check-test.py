"""Offline regression tests for the shared fitting comparison."""
import base64
import argparse
from contextlib import redirect_stdout
import importlib.util
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'docs/modeling/fit_check.py'
PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')


class Fitting(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for f in ('design.png', 'earlier.png', 'game.png'):
            (self.root/f).write_bytes(PNG)
        (self.root/'player').write_bytes(b'fixed')
        (self.root/'mesh').write_bytes(b'first')
        self.guard = dict(root=dict(rot=[0, 0, 0]), hand_l=[0, 0, 0])
        self.row = dict(tick=7, camera=[1, 2, 3])
        for side in 'ab':
            self.row[side] = dict(joints=dict(clavicle_l=[1, 1, 1], clavicle_r=[-1, 1, 1],
                                             pelvis=[0, 1, 0], hand_l=[0, 1, 1]))
        self.record('seen')

    def call(self, *args, status=0):
        p = subprocess.run([sys.executable, '-IB', str(SCRIPT), *args], cwd=self.root,
                           capture_output=True, text=True, encoding='utf8')
        self.assertEqual(p.returncode, status, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def test_profile_requires_each_intended_edit_once_on_the_right_shader(self):
        path = '/player build/night.sub'
        header = f'perf: THREE_SEN_PERF_SUB: 2 substitutions from {path}'
        scene = 'perf: substitution 0 applied 1 times to the scene shader'
        stage = 'perf: substitution 1 applied 1 times to the stage shader'

        def check(lines, status):
            (self.root/'run.log').write_text('\n'.join(lines))
            return self.call('substitutions', 'run.log', path, 'scene', 'stage', status=status)

        self.assertIn('1 applied once to stage', check([header, stage, 'startup', scene], 0))
        for lines in ([header, scene], [header, scene, scene],
                      [header, scene, stage.replace('stage', 'scene')],
                      [header, scene, stage.replace('1 times', '2 times')],
                      [header, scene, stage, stage], [header, scene, stage, header],
                      [header.replace('night', 'day'), scene, stage],
                      [header.replace('2 substitutions', '1 substitutions'), scene, stage],
                      [scene, stage]):
            with self.subTest(lines=lines):
                self.assertIn('Unchecked comparison', check(lines, 2))

    def record(self, label, *extra, status=0):
        (self.root/'pose').write_text(json.dumps(dict(version=2, poses=dict(guard=self.guard))))
        (self.root/'rows').write_text(json.dumps(dict(kind='game', hz=120, rows=[self.row])))
        return self.call('record', label, '--pose', 'pose', '--rows', 'rows', '--tick', '7',
                         '--view', 'seat', 'game.png', '--fixed', 'player', 'player',
                         '--asset', 'fighter', 'mesh', *extra, status=status)

    def compare(self, *extra, status=0, out='out', sheet='result'):
        return self.call('compare', out, '--sheet', sheet, '--seen', 'seen',
                         '--design', 'design.png', *extra, status=status)

    def test_different_baselines(self):
        self.guard['root']['rot'][0] = 0.001
        self.record('read')
        joints = self.row['a']['joints']
        for point in joints.values():
            point[0] += 0.2
        joints['hand_l'][0] += 0.046
        self.record('out')
        self.compare('--reviewed', 'read', '--concern', 'Sleeve <hang>', 'seat@0,0,1,1',
                     '--strength', 'Belt', 'earlier.png', 'seat', status=3)
        page = (self.root/'result/index.html').read_text(encoding='utf8')
        self.assertLess(page.index('Sleeve &lt;hang&gt;'), page.index('Belt'))
        self.assertLess(page.index('Last shown'), page.index('Belt'))
        self.assertIn('viewBox="0 0 1 1"', page)
        self.assertEqual(page.count('<figcaption>Outgoing · out</figcaption>'), 4)
        result = json.loads((self.root/'result/changes.json').read_text())
        self.assertEqual(result['Last shown']['channels'], ['root.rot'])
        self.assertEqual(result['Reviewed']['channels'], [])
        for delta in result.values():
            hand = delta['played']['a.hand_l']
            self.assertAlmostEqual(hand['chest_x_mm'], 46)
            self.assertAlmostEqual(hand['travel_mm'], 246)
            self.assertNotIn('b.hand_l', delta['played'])

    def test_unchanged_and_no_overwrite(self):
        self.record('out')
        self.assertIn('No reviewed baseline', self.compare())
        self.assertIn('Design', (self.root/'result/index.html').read_text(encoding='utf8'))
        self.record('out', status=2)
        self.compare(status=2)

    def test_locate_both_readings_on_last_shown_even_without_review(self):
        # The two areas belong to the same shot. Only PNG dimensions are read.
        wide = PNG[:16] + bytes.fromhex('00000780 00000438') + PNG[24:]
        for name in ('shown', 'out'):
            (self.root/'game.png').write_bytes(wide + name.encode())
            self.record(name)
        self.call('compare', 'out', '--seen', 'shown', '--design', 'design.png',
                  '--sheet', 'result', '--concern', 'Inner edge', 'seat@1380,680,120,235',
                  '--concern', 'Bend', 'seat@1440,700,80,80', status=3)
        page = (self.root/'result/index.html').read_text(encoding='utf8')
        for label, box in [('Inner edge', '1380 680 120 235'), ('Bend', '1440 700 80 80')]:
            part = page.split(f'<h2>{label}</h2>')[1].split('</section>')[0]
            x, y, w, h = box.split()
            self.assertIn(f'<rect x="{x}" y="{y}" width="{w}" height="{h}"', part)
            self.assertIn('viewBox="0 0 1920 1080"', part)
            self.assertIn('href="../shown/0.png"/></', part)
            self.assertEqual(part.count(f'viewBox="{box}"'), 2)
            self.assertLess(part.index('../shown/0.png'), part.index('<rect'))
            self.assertLess(part.rindex('../shown/0.png'), part.index('../out/0.png'))
        self.assertEqual(page.count('<rect '), 2)

    def test_focus_requires_same_frame_size(self):
        (self.root/'game.png').write_bytes(PNG[:19] + b'\x02' + PNG[20:])
        self.record('out')
        self.assertIn('dimensions', self.compare('--concern', 'Fold', 'seat@0,0,1,1', status=2))

    def test_picture_change_after_review_with_fixed_pose(self):
        second = ('--view', 'far <hand>', 'earlier.png')
        self.record('read', *second)
        (self.root/'earlier.png').write_bytes(base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNgYAAAAAMAASsJTYQAAAAASUVORK5CYII='))
        self.record('out', *second)
        text = self.call('compare', 'out', '--reviewed', 'read', '--design', 'design.png',
                         '--sheet', 'result', '--concern', 'Hand', 'far <hand>@0,0,1,1',
                         '--concern', 'Hem', 'seat@0,0,1,1', status=3)
        self.assertIn('changed since review · far <hand>', text.splitlines()[0])
        self.assertIn('Played joint positions match', text)
        page = (self.root/'result/index.html').read_text(encoding='utf8')
        self.assertNotIn('far <hand>', page)
        self.assertNotIn('<rect ', page)
        self.assertIn('href="#since-review"', page)
        section = page.split('id="since-review"')[1]
        self.assertLess(section.index('far &lt;hand&gt;'), section.index('<h2>Hand'))
        self.assertEqual(section.count('viewBox="0 0 1 1"'), 2)
        self.assertIn('<image width="1" height="1" href="../read/1.png"', section)
        self.assertIn('<image width="1" height="1" href="../out/1.png"', section)
        self.assertNotIn('<h2>Hem', section)

    def test_only_last_shown_picture_differs(self):
        (self.root/'game.png').write_bytes(PNG + b'changed')
        self.record('read')
        self.record('out')
        text = self.compare('--reviewed', 'read', status=3)
        self.assertIn('match the reviewed baseline', text.splitlines()[0])
        self.assertNotIn('#since-review', (self.root/'result/index.html').read_text(encoding='utf8'))

    def test_mesh_only_and_source_only(self):
        (self.root/'mesh').write_bytes(b'second')
        self.record('out')
        text = self.compare('--reviewed', 'seen', status=3)
        self.assertIn('Changed assets  fighter', text)
        self.assertIn('match the reviewed baseline', text)
        self.assertNotIn('focused independent check', text)
        (self.root/'mesh').write_bytes(b'first')
        self.guard['hand_l'][0] = 0.5
        self.record('hand')
        self.assertIn('Changed channels  hand_l', self.compare(out='hand', sheet='new', status=3))

    def test_mismatch(self):
        self.row['camera'][0] += 1
        self.record('angle')
        self.assertIn('Unmatched camera', self.compare(out='angle', status=2))
        self.row['camera'][0] -= 1
        del self.row['b']['joints']['hand_l']
        self.record('fewer')
        self.assertIn('Unmatched joint set', self.compare(out='fewer', status=2))
        (self.root/'player').write_bytes(b'changed')
        self.record('out')
        self.assertIn('Unmatched fixed', self.compare(status=2))

    def test_capture_validation(self):
        self.record('bad', '--view', 'seat', 'game.png', status=2)
        self.row['tick'] = 8
        self.assertIn('tick 7', self.record('missing', status=2))
        self.row['tick'] = 7
        self.guard['hand_l'][1] = float('nan')
        self.assertIn('finite', self.record('broken', status=2))

    def test_bad_view(self):
        self.record('out')
        self.assertIn('outside', self.compare('--concern', 'Pose', 'seat@1,0,1,1', status=2))
        (self.root/'out/0.png').write_bytes(b'substituted')
        self.assertIn('Stored picture changed', self.compare(sheet='second', status=2))

    def test_tag_whole_skin_only_on_fresh_copy(self):
        source = '@@ to\n    return fighter_shade(v,outside_face,visibility,true);\n@@ end\n'
        (self.root/'shader').write_text(source)
        self.call('skin-tag', 'shader', 'tag')
        self.assertEqual((self.root/'shader').read_text(), source)
        output = (self.root/'tag').read_text()
        self.assertIn('u32(v.albedo.w+.5)==1u', output)
        self.assertNotIn('toe_rest', output)
        self.call('skin-tag', 'shader', 'tag', status=2)
        self.call('skin-tag', 'tag', 'other', status=2)
        (self.root/'shader').write_text(source * 2)
        self.call('skin-tag', 'shader', 'other', status=2)
        self.assertFalse((self.root/'other').exists())

    def test_tag_only_a_known_layer(self):
        source = self.root/'shader'
        split = '    let ju_trouser = material_in == 0u && !folded_jacket;\n'
        output = '@@ to\n    return fighter_shade(v,outside_face,visibility,true);\n'
        for count in (0, 2):
            source.write_text(split * count + output)
            self.call('skin-tag', source, 'tag', '--layer', 'jacket', status=2)
        source.write_text(split + output)
        self.call('skin-tag', source, 'tag', '--layer', 'jacket')
        self.assertIn('if folded_jacket {return', (self.root/'tag').read_text())
        self.assertEqual(source.read_text(), split + output)

    @unittest.skipUnless(importlib.util.find_spec('cv2'), 'requires OpenCV with FFmpeg')
    def test_layer_requires_matched_motion(self):
        import cv2
        import numpy as np
        (self.root/'shader').write_text('    let ju_trouser = material_in == 0u && !folded_jacket;\n'
                                       '@@ to\n    return fighter_shade(v,outside_face,visibility,true);\n')
        self.call('skin-tag', 'shader', 'tag', '--layer', 'trousers')
        for name in ('shader', 'tag'):
            clip = self.root/(name + '.avi')
            writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*'FFV1'), 120, (80, 64))
            self.assertTrue(writer.isOpened())
            try:
                frame = np.zeros((64, 80, 3), dtype=np.uint8)
                frame[:8, :8] = [20, 0, 255]  # red HUD on both
                for tick in range(3):
                    if name == 'tag':
                        frame[12:22, :8] = [230, 0, 255]
                        frame[-6:, :8] = [20, 0, 255]
                        if tick == 2:
                            frame[30, 70] = [20, 0, 255]
                    writer.write(frame)
            finally:
                writer.release()
            clip.with_suffix('.log').write_text(
                f'perf: THREE_SEN_PERF_SUB: 1 substitutions from {self.root/name}\n'
                f'video: 3 pictures to {clip} (ffv1)\nprivate guard.cast abc on mesh\n'
                'private fall.dat def\nprivate reach.dat ghi\npass draws 24 from day.bin\n')
            clip.with_suffix('.fit').write_bytes(b'pose')
            clip.with_suffix('.cam').write_text('tick clock_ns pre.eye.x\n' +
                ''.join(f'{i} {i + (name == "tag")} 5\n' for i in range(3)))
        scan = ['skin-scan', 'tag.avi', '--source', 'shader', '--tag', 'tag', '--frames', '3']
        self.call(*scan, '--layer', 'trousers', status=2)
        scan.extend(['--ordinary', 'shader.avi', '--layer', 'trousers'])
        lines = self.call(*scan, '--witness', '3', '5', '14', '--layer-witness', '3', '70', '30')
        header, *rows, summary = map(json.loads, lines.splitlines())
        self.assertEqual(header['layer'], 'trousers')
        self.assertEqual(summary['layer_frames'], 3)
        self.assertCountEqual(rows[-1]['layer_patches'], [[0, 58, 8, 6, 48], [70, 30, 1, 1, 1]])
        self.assertIn('missed', self.call(*scan, '--layer-witness', '1', '4', '4', status=2))
        self.assertIn('Wrong diagnostic', self.call(*scan[:-1], 'jacket', status=2))
        for ext, old, new, reason in (('log', 'day.bin', 'old.bin', 'player input'),
                                       ('fit', 'pose', 'other', 'pose traces'),
                                       ('cam', '2 3 5', '2 3 9', 'camera traces')):
            p = self.root/('tag.' + ext)
            saved = p.read_text()
            p.write_text(saved.replace(old, new))
            self.assertIn(reason, self.call(*scan, status=2))
            p.write_text(saved)

    @unittest.skipUnless(importlib.util.find_spec('cv2'), 'requires OpenCV with FFmpeg')
    def test_visible_skin(self):
        import cv2
        import numpy as np
        (self.root/'shader').write_text('@@ to\n    return fighter_shade(v,outside_face,visibility,true);\n')
        self.call('skin-tag', 'shader', 'tag')
        video = self.root/'clip.avi'
        log = self.root/'clip.log'
        scan = ['skin-scan', video, '--source', 'shader', '--tag', 'tag', '--frames', '3']

        def capture(count=3, marked=True):
            writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*'FFV1'), 120, (80, 64))
            self.assertTrue(writer.isOpened())
            try:
                for i in range(count):
                    frame = np.zeros((64, 80, 3), dtype=np.uint8)
                    if marked:
                        frame[:10, :10] = [230, 0, 255]
                        frame[63, 79-i] = [230, 0, 255]
                    writer.write(frame)
            finally:
                writer.release()
            log.write_text(f'perf: THREE_SEN_PERF_SUB: 1 substitutions from {self.root/"tag"}\n'
                           f'video: 3 pictures to {video} (ffv1)\n')

        capture()
        lines = self.call(*scan, '--witness', '3', '77', '63')
        header, *rows, summary = map(json.loads, lines.splitlines())
        self.assertEqual(header['exclusions'], [])
        self.assertEqual(summary['scanned'], 3)
        self.assertEqual([r['picture'] for r in rows], [1, 2, 3])
        for i, row in enumerate(rows):
            self.assertCountEqual(row['patches'], [[0, 0, 10, 10, 100], [79-i, 63, 1, 1, 1]])
        self.assertIn('Missed', self.call(*scan, '--witness', '2', '79', '63', status=2))
        log.write_text(log.read_text().replace('clip.avi', 'other.avi'))
        self.call(*scan, status=2)
        for count in (2, 4):
            capture(count)
            self.assertIn('picture', self.call(*scan, status=2))
        capture(marked=False)
        self.assertIn('No skin tags', self.call(*scan, status=2))
        (self.root/'tag').write_text('hand only')
        self.assertIn('Wrong diagnostic', self.call(*scan, status=2))


class InstalledGame(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('fit_check', SCRIPT)
        self.fit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.fit)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.game = self.home/'.local/share/three-sen-play'
        self.game.mkdir(parents=True)
        (self.game/'built-commit').write_text('a'*40)
        (self.game/'three-sen-game').touch()
        for f in ('fighter.mesh', 'folds_rest.tex', 'folds_bent.tex', 'input.bin'):
            (self.home/f).touch()

    def check(self, total, status=0, message='MATCH installed', *, limit='50_000', change=False):
        source = (f'pub const TRIANGLE_BUDGET: usize = {limit};\n'
                  'pub const RUN_COUNT: usize = 7;\nlet drawn = m.drawn.indices.len() / 3;')
        raw = self.home/'input.bin'
        calls = []

        def probe(cmd, **kwargs):
            calls.append(cmd[2].name)
            if cmd[2].name == 'check.py':
                self.assertEqual(cmd[3:], [self.game/'three-sen-game', self.home, raw])
                return subprocess.CompletedProcess(cmd, status, message)
            self.assertEqual(cmd[3:], [self.home/'fighter.mesh'])
            if change:
                (self.home/'folds_bent.tex').write_bytes(b'new map')
            counts = {'seven_run_triangles': total, 'packed_triangles': 95000, 'body_triangles': 20000}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(counts))

        with patch.object(subprocess, 'run', probe), redirect_stdout(StringIO()) as out, \
                patch.object(subprocess, 'check_output', return_value=source) as git:
            result = self.fit.game_check(self.home, raw, self.home)
        self.assertEqual(calls, ['check.py', 'mesh_counts.py'])
        self.assertEqual(git.call_args.args[0][-1], 'a'*40+':crates/three-sen-game/src/mesh.rs')
        return result, out.getvalue().splitlines()[-1]

    def test_independent_loader_and_count(self):
        error = 'MISMATCH game: fighter.mesh: version 13, but the game reads versions 9, 10 and 11'
        for n in (30000, 71815):
            status, line = self.check(n, 3, error)
            self.assertEqual(status, 3)
            self.assertIn('rejects mesh version 13', line)
            self.assertIn(f'{n:,} triangles', line)
        self.assertEqual(self.check(50000)[0], 0)
        self.assertEqual(self.check(50001)[0], 3)
        self.assertEqual(self.check(50001, limit='55_000')[0], 0)

    def test_incomplete_and_changed_inputs(self):
        status, line = self.check(71815, 2, 'UNKNOWN')
        self.assertEqual(status, 2)
        self.assertIn('unverified', line)
        self.assertIn('71,815', line)
        self.assertEqual(self.check(None)[0], 2)
        self.assertEqual(self.check(10, 0, 'unexpected')[0], 2)
        status, line = self.check(10, 3, 'MISMATCH ending hash')
        self.assertEqual(status, 3)
        self.assertNotIn('rejects mesh', line)
        with self.assertRaisesRegex(ValueError, 'changed during comparison'):
            self.check(10, change=True)


class ReplayPixels(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('fit_check', SCRIPT)
        self.fit = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.fit)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.trace = self.root/'test.frames'
        self.log = self.trace.with_suffix('.log')
        self.report = ('gpu: card\ndisplay: none (headless); 120 fps\n'
                       f'video: 2 pictures to {self.trace} (libx264)\nexited at tick 2;\n')
        self.frames = '1920x1080 bgra\n1 '+'a'*64+'\n2 '+'b'*64+'\n'

    def test_pipe_counts_full_raw_pictures_only(self):
        argv = ('-nostdin -loglevel error -y -f rawvideo -pix_fmt bgra -s 1920x1080 '
                '-framerate 120 -i - -pix_fmt yuv420p').split()+[str(self.trace)]
        picture = bytes(1920*1080*4)
        for index, bad in [(7,'rgb'), (9,'1280x720'), (11,'60')]:
            with self.assertRaises(ValueError):
                self.fit.raw_frames(argv[:index]+[bad]+argv[index+1:], BytesIO())
        with self.assertRaisesRegex(ValueError, 'Partial'):
            self.fit.raw_frames(argv, BytesIO(picture[:-1]))
        self.trace.unlink()
        self.fit.raw_frames(argv, BytesIO(picture+picture))
        self.log.write_text(self.report)
        setup, rows = self.fit.picture_trace(self.trace, 2)
        self.assertEqual(setup, ('card', '1920x1080 bgra'))
        self.assertEqual(rows[0][2:], rows[1][2:])
        with self.assertRaises(FileExistsError):
            self.fit.raw_frames(argv, BytesIO())

    def test_bad_order_count_and_unmatched_logs(self):
        self.log.write_text(self.report)
        for data in (self.frames[:-3], self.frames.replace('2 ', '1 '), self.frames+'\n',
                     self.frames.replace('bgra', 'rgb')):
            self.trace.write_text(data)
            with self.assertRaises(ValueError):
                self.fit.picture_trace(self.trace, 2)
        self.trace.write_text(self.frames)
        for log in (self.report.replace('test.frames', 'other.frames'),
                    self.report.replace('2 pictures', '3 pictures'), self.report.replace('tick 2', 'tick 3'),
                    self.report+'perf: THREE_SEN_PERF_SUB: stale', self.report*2):
            self.log.write_text(log)
            with self.assertRaises(ValueError):
                self.fit.picture_trace(self.trace, 2)

    def compare(self, change=''):
        before, after, replay = [self.root/name for name in ('before','after','replay')]
        for p in (before, after, replay):
            p.write_text(p.name)
        for name in ('folds_rest.tex', 'folds_bent.tex', 'guard.cast', 'digit-mask.bin', 'reach.dat', 'fall.dat'):
            (self.root/name).touch()
        (self.root/'fighter.mesh').write_bytes(struct.pack('<4sIIIB4sBB6f20x', b'3SNM', 13, 1, 1,
                                                         4, b'head', 0, 0, 1, 0, 0, 1, 0, 1))
        args = argparse.Namespace(before=before, after=after, pack=self.root, input=replay, dev=None,
                                  stage='default', view=None, frames=2, out=self.root/('out'+change))
        def play(cmd, **kwargs):
            self.assertIn('--headless', cmd)
            self.assertNotIn('DISPLAY', kwargs['env'])
            out = cmd[-1]
            report, frames = self.report.replace(str(self.trace), str(out)), self.frames
            if cmd[0] == after:
                if change == 'gpu':
                    report = report.replace('card', 'other')
                if change == 'format':
                    frames = frames.replace('bgra', 'rgba')
                if change == 'pixel':
                    frames = frames.replace('b'*64, 'd'*64)
                if change == 'input':
                    replay.write_text('changed')
            kwargs['stdout'].write(report)
            out.write_text(frames)
        with patch.dict(os.environ, SLOT_GPU_CARD='card', SLOT_GPU_HELD='card', THREE_SEN_PERF_SUB='',
                        THREE_SEN_PERF_SKIP=''), patch.object(subprocess, 'run', play), redirect_stdout(StringIO()):
            return self.fit.replay_pixels(args)

    def test_comparison_distinguishes_different_and_unknown(self):
        self.assertEqual(self.compare(), 0)
        self.assertEqual(self.compare('pixel'), 3)
        for reason in ('input','format','gpu'):
            with self.assertRaises(ValueError):
                self.compare(reason)


class Stance(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        names = b'head pelvis chest hand_l hand_r foot_l foot_r'.split()
        with (self.root/'fighter.mesh').open('wb') as out:
            out.write(struct.pack('<4sIII', b'3SNM', 13, 1, len(names)))
            for name in names:
                out.write(bytes([len(name)]) + name + struct.pack('<BB6f20x', 0, 0, 1, 0, 0, 1, 0, 1))

    def test_skin_uses_bone_order_from_the_replayed_mesh(self):
        src = '@@ from\nbase\n@@ to\nfit\n@@ end\n'
        (self.root/'day.sub').write_text(src)

        def tag(bone, source='day.sub', out='test.sub'):
            return subprocess.run([sys.executable, '-IB', str(SCRIPT), 'skin-bone', source, out,
                                   '--mesh', 'fighter.mesh', '--bone', bone],
                                  cwd=self.root, capture_output=True, text=True).returncode

        self.assertEqual(tag('head'), 0)
        diagnostic = (self.root/'test.sub').read_text()
        self.assertTrue(diagnostic.startswith(src))
        self.assertIn('bones==vec4u(0u)', diagnostic)
        self.assertIn('v.toe_rest.y>.99', diagnostic)
        self.assertIn('if material_in==1u', diagnostic)
        self.assertEqual(tag('chest'), 2)
        self.assertEqual(tag('chest', 'test.sub', 'bad.sub'), 2)
        self.assertEqual(tag('missing', out='bad.sub'), 2)
        self.assertFalse((self.root/'bad.sub').exists())
        self.assertEqual((self.root/'day.sub').read_text(), src)
        self.assertEqual((self.root/'test.sub').read_text(), diagnostic)
        self.assertEqual(tag('hand_r', out='right.sub'), 0)
        right = (self.root/'right.sub').read_text()
        self.assertIn('bones==vec4u(4u)', right)
        self.assertIn('v.toe_rest.x>.99', right)

    def test_bone_log_checks_the_actual_scene_substitutions(self):
        (self.root/'day.sub').write_text('@@ from\na\n@@ to\nb\n@@ end\n')
        cmd = [sys.executable, '-IB', str(SCRIPT), 'skin-bone', 'day.sub', 'test.sub',
               '--mesh', 'fighter.mesh', '--bone', 'head']
        subprocess.run(cmd, cwd=self.root, check=True, capture_output=True)
        lines = ['perf: THREE_SEN_PERF_SUB: 3 substitutions from test.sub',
                 'perf: substitution 1 applied 1 times to the scene shader',
                 'perf: substitution 2 applied 1 times to the scene shader']
        good = '\n'.join(lines)
        for report in (good, 'three-sen-game: THREE_SEN_PERF_SUB: missing',
                       good.replace('test.sub', 'day.sub'), good.replace('3 substitutions', '2 substitutions'),
                       good.replace('scene shader', 'menu shader'), good.replace('applied 1', 'applied 2'),
                       '\n'.join(lines[:-1]), good+'\n'+good):
            (self.root/'play.log').write_text(report)
            p = subprocess.run([*cmd, '--log', 'play.log'], cwd=self.root, capture_output=True)
            self.assertEqual(p.returncode, 0 if report == good else 2, report)

    def test_hand_tag_inside_existing_movement_edits(self):
        rest = ('        vec3f(select(abs(position.x),position.x,extra.y==0u || '
                '(extra.y==1u && vertex>=g.hand_runs.x)), select(-position.y,blocked,coatOnly), '
                'select(position.z,tailorZ,coatOnly)) * 1000.0,')
        call = '    return fighter_shade(v,outside_face,visibility,true);'
        other = '@@ from\na\n@@ to\nb\n@@ end\n'
        fragment = f'@@ from\nold light\n@@ to\n{call}\n}}\n@@ end\n'
        vertex = f'@@ from\nold rest\n@@ to\n{rest}\n@@ end\n'
        source = fragment + other + vertex + other
        src, dst = self.root/'night.sub', self.root/'hand.sub'
        src.write_text(source)
        cmd = [sys.executable, '-IB', str(SCRIPT), 'skin-bone', 'night.sub', 'hand.sub',
               '--mesh', 'fighter.mesh', '--bone', 'hand_l']
        subprocess.run(cmd, cwd=self.root, check=True, capture_output=True)
        diagnostic = dst.read_text()
        self.assertEqual(src.read_text(), source)
        self.assertEqual(diagnostic.count('@@ end'), 4)
        self.assertIn('select(0.,1.,vertex>=g.hand_runs.x)', diagnostic)
        self.assertIn('bones==vec4u(3u)', diagnostic)
        self.assertIn('vec4f(0.,1.,1.,1.)', diagnostic)
        self.assertEqual(diagnostic.count(other), 2)

        def applied(i, label):
            return f'perf: substitution {i} applied 1 times to the {label} shader\n'

        header = 'perf: THREE_SEN_PERF_SUB: 4 substitutions from hand.sub\n'
        scene, hills = applied(2, 'scene'), applied(0, 'hills')
        good = header + scene + hills
        for report in (good, header + scene, header + hills, header + scene + applied(3, 'scene'),
                       header + scene + applied(0, 'scene'), good + hills, good + applied(2, 'hills')):
            (self.root/'play.log').write_text(report)
            p = subprocess.run([*cmd, '--log', 'play.log'], cwd=self.root, capture_output=True)
            self.assertEqual(p.returncode, 0 if report == good else 2, report)
        dst.unlink()
        for invalid in (fragment, vertex, source + fragment, source + vertex, diagnostic,
                        source.replace('old light', call).replace(call+'\n}', 'new light'),
                        source.replace('@@ from', '@@ to', 1)):
            src.write_text(invalid)
            p = subprocess.run(cmd, cwd=self.root, capture_output=True)
            self.assertEqual(p.returncode, 2, invalid)
            self.assertFalse(dst.exists())

    def trace(self, name, change, frames=22, entries=(15, 9)):
        with (self.root/(name+'.fit')).open('w') as fit, (self.root/(name+'.cam')).open('w') as cam:
            print('tick live a1 t1 a2 t2 p1.x p1.y p2.x p2.y line pre.eye.x clock_ns', file=cam)
            for i in range(frames + 1):
                actions = ['Stand' if i >= g else a for g, a in zip(entries, ['Finish', 'Blockstun'])]
                print(i, i, actions[0], i, actions[1], i, -1, 0, 1, 0, 0, 0, i, file=cam)
                for seat in (1, 2):
                    row = [i, seat] + [0]*7 + [48, 8] + [0]*776
                    # Identity skinning transforms and a head translation.
                    for joint in range(7):
                        for offset in (0, 5, 10, 15):
                            row[11 + 16*joint + offset] = 1
                    row[23] = change(i, seat) / 1000
                    print(*row, file=fit)
        return name+'.fit'

    def check(self, *args, status=0):
        p = subprocess.run([sys.executable, '-IB', str(SCRIPT), 'stance', '--mesh', 'fighter.mesh', *args],
                           cwd=self.root, capture_output=True, text=True)
        self.assertEqual(p.returncode, status, p.stdout + p.stderr)
        self.assertNotIn('Traceback', p.stderr)
        return p.stdout + p.stderr

    def test_both_entries_including_first_step(self):
        old = self.trace('base', lambda i, s: min(i, 8)*12)
        new = self.trace('trial', lambda i, s: min(i, 8)*12 + 24*(i >= (15 if s == 1 else 9)))
        out = self.check(new, '--before', old, status=3)
        self.assertIn('P1 Finish to Stand g15-20 head', out)
        self.assertIn('P2 Blockstun to Stand g9-14 head', out)
        self.assertEqual(out.count('peak mm/tick 0.00 -> 24.00 CHECK'), 2)
        self.check(old, '--before', old)
        changed_early = self.trace('early', lambda i, s: min(i, 8)*12 + 24)
        self.check(changed_early, '--before', old)

    def test_incomplete_or_mismatched_evidence(self):
        old = self.trace('base', lambda *_: 0)
        wrong = self.trace('other', lambda *_: 0, entries=(15, 10))
        self.check(wrong, '--before', old, status=2)
        short = self.trace('short', lambda *_: 0, frames=19)
        self.check(short, '--before', short, status=2)
        self.check(old, '--breath', '1', status=2)
        invalid = self.trace('nan', lambda *_: float('nan'))
        self.check(invalid, '--before', old, status=2)
        cam = self.root/'base.cam'
        rows = cam.read_text().splitlines()
        cam.write_text('\n'.join(rows[:-1]))
        self.check(old, '--before', old, status=2)
        (self.root/'fighter.mesh').write_bytes(b'bad')
        self.check(old, '--before', old, status=2)

    def test_wrist_rotates_while_head_matches(self):
        old = self.trace('base', lambda *_: 0)
        new = self.trace('trial', lambda *_: 0)
        path = self.root/new
        rows = path.read_text().splitlines()
        # P2 left hand at entry. Its rest point turns from +x to +y.
        row = rows[2*9+1].split()
        start = 11 + 3*16
        row[start:start+2] = ['0', '1']
        row[start+4:start+6] = ['-1', '0']
        rows[2*9+1] = ' '.join(row)
        path.write_text('\n'.join(rows))
        out = self.check(new, '--before', old, status=3)
        self.assertIn('P2 Blockstun to Stand g9-14 hand_l', out)
        self.assertIn('0.00 -> 1414.21 CHECK', out)
        self.assertEqual(out.count('CHECK'), 1)

    def test_full_wait_and_startup(self):
        idle = self.trace('idle', lambda i, s: 100 if i == 0 else 13*(i > 60), frames=121, entries=(0, 0))
        out = self.check(idle, '--breath', '1')
        self.assertIn('opening g1-60 span mm head 0.00', out)
        self.assertIn('full g1-121 span mm head 13.00', out)
        self.check(idle, '--breath', '1.01', status=2)
        self.check(idle, '--before', idle, status=2)
        move = self.trace('move', lambda *_: 0, frames=121)
        self.check(move, '--breath', '1', status=2)


if __name__ == '__main__':
    unittest.main()
