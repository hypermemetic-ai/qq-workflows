"""Offline regression tests for the shared fitting comparison."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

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
        self.assertLess(page.index('Belt'), page.index('Last shown'))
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


if __name__ == '__main__':
    unittest.main()
