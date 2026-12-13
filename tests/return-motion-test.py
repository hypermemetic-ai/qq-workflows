"""Synthetic motion_rows controls. No game, assets or renderer required."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import return_motion as check


def take(outcome="hit", seat=1):
    def body(action, tick, move):
        return dict(action=action, at=tick, move=move, soles=[0., 0.], place=[0., 0.],
                    joints={j: [0., 0., 0.] for j in
                            check.LIMBS + ['pelvis', 'chest', 'foot_l', 'foot_r']})
    rows = []
    for t in range(120):
        a = body('Stand', t, 'guard')
        b = body('Stand', t, 'guard')
        if 5 <= t < 35:
            a = body('Swing', t-5, 'swing')
        if 12 <= t < 38 and outcome != 'miss':
            b = body('Hitstun' if outcome == 'hit' else 'Blockstun', t-12, 'reaction')
        rows.append(dict(tick=t+10, a=a, b=b))
    return dict(format="three-sen-motion 1", hz=120, kind="game", player=seat,
                bodies={'a': f'player {seat}', 'b': f'player {3-seat}'},
                checkout='studio', rules=None, press=15, rows=rows)


def flags(data, outcome='hit', seat=1):
    return ' '.join(flag for _, cues in check.inspect_take(data, 'Swing', outcome, seat, 8)
                    for flag in cues)


class ReturnMotion(unittest.TestCase):
    def test_block_that_opens_before_stand_without_a_second_reset(self):
        d = take('guarded', 2)
        for i, row in enumerate(d['rows']):
            # The sharp arrival is deliberate. The same return distance
            # spread over eight ticks should give different peaks.
            if i >= 12:
                row['b']['joints']['hand_l'][0] = .2 - .04 * min(2, max(0, i-30))
                row['b']['joints']['hand_r'][0] = .2 - .01 * min(8, max(0, i-24))
        (attacker, _), (defender, cues) = check.inspect_take(d, 'Swing', 'guarded', 2, 8)
        self.assertEqual([], cues)
        self.assertNotIn('block g', attacker)
        self.assertIn('block g22', defender)
        self.assertIn('hand_l 0,0,0,80,0', defender)
        self.assertIn('peak 40.0@g41/80.0@g42', defender)
        self.assertIn('hand_r 0,0,60,20,0', defender)
        self.assertIn('/20.0@', defender)
        for outcome in ('hit', 'miss'):
            result = check.inspect_take(take(outcome), 'Swing', outcome, 1, 8)
            self.assertNotIn('block g', result[1][0])

    def test_held_crouch_releases_after_stun_and_reverses(self):
        d = take('guarded')
        for row in d['rows'][38:54]:
            row['b'].update(action='Crouch', move='crouch')
        d['rows'][54]['b']['joints']['pelvis'][0] = .12
        result = check.inspect_take(d, 'Swing', 'guarded', 1, 8)
        self.assertIn('pelvis 0,0,0,0,0,0,120,120,0', result[1][0])
        self.assertIn('peak 120.0@g64', result[1][0])

    def test_count_path_even_when_the_foot_ends_on_its_mark(self):
        d = take()
        for i in range(48, 58):
            d['rows'][i]['a']['joints']['foot_l'][0] = .035
        self.assertIn('foot_l g58-68 Stand path 70.0', flags(d))

    def test_soles_down_and_no_game_translation(self):
        d = take('guarded', 2)
        for row in d['rows'][21:]:
            for foot in ('foot_l', 'foot_r'):
                row['b']['joints'][foot][0] = .05
        self.assertIn('both grounded', flags(d, 'guarded', 2))
        for row in d['rows'][21:]:
            row['b']['place'][0] = .05
        self.assertEqual('', flags(d, 'guarded', 2))

    def test_touch_and_knee_reversal_before_stand(self):
        d = take('miss')
        for i in (15, 16, 17, 21, 22, 23):
            d['rows'][i]['a']['soles'][1] = .006
        d['rows'][17]['a']['joints']['shin_r'][0] = -.058
        report = flags(d, 'miss')
        self.assertIn('down g28 up again g31', report)
        self.assertIn('shin_r reversal g27', report)

    def test_contact_and_weight_transfer_are_allowed(self):
        d = take()
        d['rows'][12]['b']['joints']['shin_l'][0] = .13
        for start, leg in [(16, 0), (20, 1), (26, 0)]:
            for row in d['rows'][start:start+4]:
                row['b']['soles'][leg] = .04
        self.assertEqual('', flags(d))

    def test_one_foot_slides_before_stand_after_landing(self):
        d = take()
        for i in range(14, 18):
            d['rows'][i]['a']['soles'][1] = .02
        for row in d['rows'][27:]:
            row['a']['joints']['foot_r'][0] = .042
        self.assertIn('foot_r planted', flags(d))

    def test_passive_miss_and_idle(self):
        d = take('miss')
        for i, row in enumerate(d['rows']):
            row['b']['joints']['hand_r'][2] = .001 * (i % 2)
        self.assertEqual('', flags(d, 'miss'))
        d['rows'][52]['b']['joints']['hand_r'][2] += .04
        self.assertIn('hand_r', flags(d, 'miss'))

    def test_moving_opponent_can_finish_walking_but_cannot_hide_a_restart(self):
        d = take('miss')
        for row in d['rows'][5:40]:
            row['b'].update(action='WalkBack', move='walk_back')
            row['b']['joints']['foot_r'][0] = .08
        self.assertEqual('', flags(d, 'miss'))
        d['rows'][55]['b']['joints']['foot_r'][1] = .04
        self.assertIn('foot_r', flags(d, 'miss'))

    def test_string_uses_last_contact_even_if_stun_continues(self):
        d = take()
        for row in d['rows'][2:12]:
            row['b'].update(action='Hitstun', move='old', at=row['tick']-12)
        self.assertEqual('', flags(d))
        with self.assertRaises(ValueError):
            flags(d, 'miss')

    def test_bad_inputs_do_not_clear(self):
        for change in (lambda r: r.pop(15), lambda r: r.__delitem__(slice(74, None)),
                       lambda r: r[71]['a'].update(action='Other'),
                       lambda r: r[-2]['b']['joints']['hand_l'].__setitem__(0, .08),
                       lambda r: r[13]['b']['soles'].__setitem__(0, float('nan'))):
            d = take()
            change(d['rows'])
            with self.assertRaises(ValueError):
                flags(d)

    def test_matrix_integrity_and_extra_route(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(StringIO()):
            args = ['--action', 'Swing', '--miss-active', '8']
            for kind in check.OUTCOMES:
                args.append('--' + kind)
                for seat in (1, 2):
                    file = Path(folder) / f'{kind}-{seat}'
                    file.write_text(json.dumps(take(kind, seat)))
                    args.append(str(file))
            self.assertEqual(0, check.main(args))
            self.assertEqual(2, check.main(args[:-1] + [args[-2]]))
            d = take('miss', 2)
            d['rows'][66]['b']['joints']['shin_l'][0] = .03
            path = Path(folder) / 'extra'
            path.write_text(json.dumps(d))
            extra = args + ['--extra', 'miss', args[-2], str(path)]
            self.assertEqual(3, check.main(extra))
            d['checkout'] = 'other'
            path.write_text(json.dumps(d))
            self.assertEqual(2, check.main(extra))
            path.unlink()
            self.assertEqual(2, check.main(extra))


if __name__ == '__main__':
    unittest.main()
