"""Synthetic motion_rows controls. No game, assets or renderer required."""
from contextlib import redirect_stderr, redirect_stdout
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
                checkout='studio', rules=None, press=15, rows=rows, case='swing', source='script')


def flags(data, outcome='hit', seat=1):
    return ' '.join(flag for _, cues in check.inspect_take(data, 'Swing', outcome, seat, 8)
                    for flag in cues)


class ReturnMotion(unittest.TestCase):
    def test_sole_trace_starts_before_the_press_and_follows_both_bodies(self):
        for outcome in check.OUTCOMES:
            for seat in (1, 2):
                d = take(outcome, seat)
                for i, row in enumerate(d['rows']):
                    if i < 4:
                        row['a']['soles'] = [.1, .1]  # earlier approach
                    if 5 <= i < 8:
                        row['a']['soles'] = [.003, .06]
                    if 8 <= i < 11:
                        row['a']['soles'] = [.11, .085 if i == 9 else .004]
                    if 11 <= i < 15:
                        row['a']['soles'] = [.09, 0]
                row = d['rows'][10]
                row['b']['soles'] = [.02, .03]
                (a, _), (b, _) = check.inspect_take(d, 'Swing', outcome, seat, 8)
                self.assertIn('press g15 | LR g14 | L g15-17 | clear g18-20 '
                              '(lower sole peak 85.0 mm) | R g21-24 | LR g25-129', a)
                self.assertIn('LR g14-19 | clear g20 (lower sole peak 20.0 mm) | LR g21-129', b)
                self.assertNotIn('clear g10', a)

    def test_sole_trace_distinguishes_a_step_from_an_intended_jump(self):
        step = [(0, 10), (0, 0), (10, 0)]
        self.assertIn('L g1 | LR g2 | R g3', check.sole_trace(step, 1, 1))
        d = take()
        d['rows'][6]['a']['soles'] = [.1, .1]
        summary, cues = check.inspect_take(d, 'Swing', 'hit', 1, 8)[0]
        self.assertIn('clear g16 (lower sole peak 100.0 mm)', summary)
        self.assertEqual([], cues)
        d['rows'][6]['a']['soles'] = [0, float('nan')]
        with self.assertRaises(ValueError):
            check.inspect_take(d, 'Swing', 'hit', 1, 8)

    def test_guard_detail_tracks_each_drawing_independently_of_control(self):
        d = take()
        for row in d['rows'][35:60]:
            row['a']['move'] = 'swing'
        (a, ca), (b, cb) = check.inspect_take(d, 'Swing', 'hit', 1, 8)
        self.assertIn('Stand g45 guard g70', a)
        self.assertIn('hands and head, consecutive frames g64-76', a)
        self.assertIn('hands and head, consecutive frames g42-54', b)
        self.assertEqual([], ca + cb)
        miss = take('miss')
        still = check.inspect_take(miss, 'Swing', 'miss', 1, 8)[1][0]
        self.assertNotIn('consecutive frames', still)

    def test_guard_detail_precedes_the_end_of_a_walking_settle(self):
        d = take('miss')
        for row in d['rows'][12:30]:
            row['b'].update(action='WalkForward', move='walk')
        for row in d['rows'][30:40]:
            row['b']['soles'][0] = .02
        summary = check.inspect_take(d, 'Swing', 'miss', 1, 8)[1][0]
        self.assertIn('walk held g50', summary)
        self.assertIn('hands and head, consecutive frames g34-46', summary)

    def test_guard_restarts_the_whole_trunk_on_both_seats(self):
        # A relative arm test sees no change when the whole upper body rises.
        for outcome in ("hit", "guarded"):
            for seat in (1, 2):
                d = take(outcome, seat)
                for i, row in enumerate(d["rows"][38:], 1):
                    for j in ["pelvis", "chest", *check.LIMBS]:
                        row["b"]["joints"][j][2] += .004 * min(i, 6)
                self.assertIn("guard surge g48-53 mm per 6 ticks pelvis 0.0/24.0/0.0",
                              flags(d, outcome, seat))

    def test_continuous_rise_and_contact_are_not_restarts(self):
        d = take()
        for i, row in enumerate(d["rows"][12:]):
            for j in ["pelvis", "chest", *check.LIMBS]:
                row["b"]["joints"][j][2] = -.15 + .004 * min(i, 36)
        self.assertEqual("", flags(d))

    def test_support_changes_before_landing(self):
        d = take()
        for row in d["rows"][31:39]:
            row["a"]["soles"][1] = .055
        for row in d["rows"][35:45]:
            row["a"]["soles"][0] = .0288
        self.assertIn("both soles clear g45-48 peak 28.8", flags(d))
        d["rows"][35]["a"]["soles"][0] = 0.
        self.assertIn("both soles clear g46-48", flags(d))

    def test_grounded_transfer_and_preexisting_flight(self):
        for soles in (
            [(0, 30), (0, 0), (20, 0)],  # ordinary step
            [(0, 30), (12, 30), (0, 30)],  # same foot
            [(0, 0), (30, 30), (0, 0)],  # jump
            [(30, 10), (12, 30), (20, 0)],  # already airborne at release
        ):
            self.assertEqual([], list(check.support_gaps(soles, 1)))
        self.assertEqual([(1, 1, 12)], list(check.support_gaps([(30, 0), (30, 12), (0, 30)], 1)))

    def test_backdash_and_hit_flight_before_release(self):
        for outcome, action in (("miss", "Backdash"), ("hit", "Hitstun")):
            d = take(outcome)
            for i in range(12, 38):
                b = d["rows"][i]["b"]
                b.update(action=action, move="flight", at=i-12)
                b["soles"] = [.03 if i >= 18 else 0., .02 if i < 25 else 0.]
            self.assertEqual("", flags(d, outcome))

    def test_early_climb_in_both_versions_despite_a_clean_return(self):
        d = take('guarded')
        for i, row in enumerate(d['rows'][12:]):
            # All joints yield together. Only the wrist continues up.
            for point in row['b']['joints'].values():
                point[2] -= .012 * min(i, 8)
            row['b']['joints']['hand_l'][2] += .014 * min(i, 8)
        summary, cues = check.inspect_take(d, 'Swing', 'guarded', 1, 8, d)[1]
        self.assertEqual([], cues)
        self.assertIn('cover g22 ticks -2..+8', summary)
        self.assertIn('hand_l head dz 0,0,0,14,28,42,56,70,84,98,112', summary)
        self.assertIn('forearm_l head dz 0,0,0,0,0,0,0,0,0,0,0', summary)
        self.assertIn('chest 3D 0,0,0,14,28,42,56,70,84,98,112', summary)

    def test_sideways_detour_and_changed_contact_even_if_the_hold_is_still(self):
        prior = take('guarded')
        d = take('guarded')
        for row in d['rows'][12:]:
            row['b']['joints']['hand_r'][0] = .06
        d['rows'][15]['b']['joints']['forearm_r'][1] = .09
        summary, cues = check.inspect_take(d, 'Swing', 'guarded', 1, 8, prior)[1]
        self.assertIn('head 3D 0,0,0,0,0,90,0,0,0,0,0', summary)
        self.assertIn('forearm_r', cues[0])
        self.assertIn('90.0 at g25', cues[0])
        d['rows'][15]['b']['joints']['forearm_r'][1] = 0.
        self.assertIn('hand_r', check.inspect_take(d, 'Swing', 'guarded', 1, 8, prior)[1][1][0])

    def test_linked_blocks_keep_separate_clocks(self):
        d = take('guarded')
        d['rows'][5]['a'].update(action='Jab', at=0)
        d['rows'][5]['b'].update(action='Blockstun', at=0)
        summary, _ = check.inspect_take(d, 'Swing', 'guarded', 1, 8)[1]
        self.assertIn('cover g15 ticks -2..+6', summary)
        self.assertIn('cover g22 ticks -2..+8', summary)
        with self.assertRaisesRegex(ValueError, 'incomplete guard'):
            check.inspect_take(d, 'Swing', 'guarded', 1, 8, d)
        with self.assertRaisesRegex(ValueError, 'matching inputs'):
            check.inspect_take(d, 'Swing', 'guarded', 1, 8, take('guarded'))

    def test_guard_controls_are_matched_by_seat_and_input(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(StringIO()) as log:
            args = ['--action', 'Swing', '--miss-active', '8']
            for kind in check.OUTCOMES + ('guard-control',):
                args.append('--' + kind)
                for seat in (1, 2):
                    file = Path(folder) / f'{kind}-{seat}'
                    file.write_text(json.dumps(take('guarded' if kind == 'guard-control' else kind, seat)))
                    args.append(str(file))
            self.assertEqual(0, check.main(args))
            self.assertEqual(2, check.main(args[:-1] + [args[-2]]))
            d = take('guarded', 2)
            d['rows'][12]['b']['joints']['hand_r'][0] += .05
            file.write_text(json.dumps(d))
            self.assertEqual(3, check.main(args))
            self.assertIn('cover g22 changed vs control', log.getvalue())
            d['source'] = 'other'
            file.write_text(json.dumps(d))
            self.assertEqual(2, check.main(args))
            d['source'] = 'script'
            d['rows'][17]['a']['at'] += 1
            file.write_text(json.dumps(d))
            self.assertEqual(2, check.main(args))
            self.assertIn('action clocks differ at g27', log.getvalue())
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                check.main(args + ['--extra', 'guarded', *args[-2:]])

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
        self.assertNotIn('planted jump', report)

    def test_planted_knee_jumps_then_stops_without_reversing(self):
        for seat in (1, 2):
            d = take(seat=seat)
            for i, row in enumerate(d['rows']):
                # Two smaller steps during recovery, then one at the Stand transition.
                if i >= 20:
                    row['a']['joints']['shin_l'][0] = .024 if i == 20 else .044
                if i >= 35:
                    if i < 48:
                        row['a']['move'] = 'swing'
                    row['a']['joints']['shin_r'][1] = .053 if i == 35 else .054
                    row['a']['joints']['pelvis'][1] = .002
            report = flags(d, seat=seat)
            self.assertIn('shin_l planted jump g30-31 44.0 mm', report)
            self.assertIn('shin_r planted jump g45 53.0 mm', report)
            self.assertEqual(2, report.count('planted jump'))

    def test_knee_travel_with_support_or_momentum(self):
        for joint in ('pelvis', 'foot_r', 'lift', 'turn'):
            d = take()
            for i, row in enumerate(d['rows'][20:]):
                b = row['b']
                if joint == 'turn':
                    # A fast continuous arc with no isolated jump.
                    b['joints']['shin_r'][:2] = [[.015, 0], [.035, .015],
                                                 [.050, .035], [.050, .05]][min(i, 3)]
                else:
                    b['joints']['shin_r'][0] = .051
                    if joint == 'lift':
                        b['soles'][1] = .020 if i < 3 else 0.
                    else:
                        b['joints'][joint][0] = .010
            self.assertNotIn('planted jump', flags(d), joint)

    def test_airborne_return_on_both_actors_and_seats(self):
        for outcome in check.OUTCOMES:
            for seat in (1, 2):
                d = take(outcome, seat)
                for who, side, joint in [('a', 1, 'foot_r'), ('b', 0, 'foot_l')]:
                    for i, mm in enumerate([320, 210, 160, 207, 256, 225, 90], 20):
                        q = d['rows'][i][who]
                        q['soles'][side] = .050
                        q['joints'][joint][side] = (3-2*seat)*mm/1000
                        q['joints']['pelvis'][side] = (i-20)*.020
                        q['place'][side] = (i-20)*.005
                for (summary, cues), joint in zip(check.inspect_take(d, 'Swing', outcome, seat, 8),
                                                   ['foot_r', 'foot_l']):
                    self.assertIn(f'{joint} g32-34 away from plant g37 96.0 mm '
                                  '(ankle 96.0, pelvis 40.0, place 10.0)', cues, summary)

    def test_early_swing_does_not_mask_another_turn_before_plant(self):
        gaps = [350, 330, 440, 520, 205, 160, 158, 164, 159, 254, 200, 0]
        self.assertEqual([(1, 3), (6, 9)], list(check.retreats(gaps)))
        for path in ([10, 99, 88, 50, 0], [220, 60, 70, 40, 0], [115, 110, 140, 0]):
            self.assertEqual([], list(check.retreats(path)))

    def test_counter_only_reversal_requests_inspection(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(StringIO()) as trace:
            args = ['--action', 'Swing', '--miss-active', '8']
            for name in (*check.OUTCOMES, 'counter'):
                counter = name == 'counter'
                args.extend(['--extra', 'hit'] if counter else ['--' + name])
                for seat in (1, 2):
                    d = take('hit' if counter else name, seat)
                    if counter and seat == 2:
                        for i, x in enumerate([.300, .150, .246, .060], 26):
                            q = d['rows'][i]['b']
                            q['soles'][0] = .030
                            q['joints']['foot_l'][0] = x
                    path = Path(folder) / f'{name}-{seat}.json'
                    path.write_text(json.dumps(d))
                    args.append(str(path))
            self.assertEqual(0, check.main(args[:-4]))
            self.assertEqual(3, check.main(args))
            turns = [line for line in trace.getvalue().splitlines() if 'away from plant' in line]
            self.assertEqual(1, len(turns))
            self.assertIn('counter-2.json b Stand', turns[0])
            self.assertIn('foot_l g37-38 away from plant g40 96.0 mm', turns[0])

    def test_no_bridge_across_plants_or_unknown_touchdown(self):
        points = {'foot_l': [(x, 0, i*50) for i, x in enumerate([200, 20, 0, 95, 35, 0])]}
        for heights in ([60, 45, 3, 65, 10, 0], [50]*6):
            cues = check.swing_returns(points, [], [(z, 0) for z in heights],
                                       0, 0, 'foot_l', int)
            self.assertEqual([], list(cues))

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


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.takes = {}
        for seat in (1, 2):
            for action in ('Stand', 'WalkForward', 'Jab'):
                data = take('guarded', seat)
                data['rows'][38]['b'].update(action=action, at=1)
                self.takes[action, seat] = data

    def run_check(self):
        args = ['handoff', '--body', 'b', '--tick', '48']
        for action in ('Stand', 'WalkForward', 'Jab'):
            args.extend(['--wait'] if action == 'Stand' else ['--start', action])
            for seat in (1, 2):
                path = self.root / f'{action}-{seat}.json'
                path.write_text(json.dumps(self.takes[action, seat]))
                args.append(str(path))
        with redirect_stdout(StringIO()) as log:
            status = check.main(args)
        self.output = log.getvalue()
        return status

    def test_both_seats_and_alternative_starts(self):
        self.assertEqual(0, self.run_check())
        start = self.takes['Jab', 2]['rows'][38]['b']
        start['joints']['foot_l'][0] = .070
        self.assertEqual(3, self.run_check())
        self.assertIn('LOOK P2 b g48 Blockstun -> Jab', self.output)
        self.assertIn('apart 70.00/0.00', self.output)
        start['place'][0] = .01
        self.assertEqual(0, self.run_check())
        start['joints']['foot_r'][0] = .069
        self.assertEqual(3, self.run_check())

    def test_separation_alone_is_not_an_ankle_jump(self):
        self.takes['Stand', 1]['rows'][38]['b']['joints']['foot_l'][2] = -.003
        self.takes['WalkForward', 1]['rows'][38]['b']['joints']['foot_l'][2] = .008
        self.assertEqual(0, self.run_check())
        self.assertIn('apart 11.00/0.00', self.output)

    def test_reject_unpaired_or_mistimed_branches_even_after_a_flag(self):
        self.takes['Jab', 1]['rows'][38]['b']['joints']['foot_r'][0] = .07
        original = json.dumps(self.takes['Jab', 2])
        for edit in (lambda d: d.update(hz=60), lambda d: d.update(player=1),
                     lambda d: d.update(rules='different'), lambda d: d.update(press=16),
                     lambda d: d['rows'][37]['a'].update(at=99),
                     lambda d: d['rows'][38]['b'].update(action='Stand'),
                     lambda d: d['rows'][38]['b'].update(at=2),
                     lambda d: d['rows'].pop(10), lambda d: d['rows'].__delitem__(slice(38, None))):
            data = self.takes['Jab', 2] = json.loads(original)
            edit(data)
            self.assertEqual(2, self.run_check(), self.output)
        self.takes['Jab', 2] = json.loads(original)
        self.takes['Stand', 2]['rows'][38]['b']['action'] = 'Blockstun'
        self.assertEqual(2, self.run_check())


class GuardEntry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old, self.new = (Path(tmp.name) / name for name in ('old', 'new'))
        for root in (self.old, self.new):
            root.mkdir()
            for seat in (1, 2):
                for name, action in [('jab', 'Jab'), ('walk', 'WalkForward'), ('stop', 'Stand')]:
                    data = take('miss', seat)
                    data.update(checkout=root.name, case=name, source=name)
                    data['rows'] = data['rows'][:12]
                    for i, row in enumerate(data['rows']):
                        if i >= 5:
                            row['a']['action'] = action
                        if name == 'stop' and i < 5:
                            row['b']['action'] = 'WalkForward'
                    (root / f'{name}-p{seat}.json').write_text(json.dumps(data))

    def run_check(self, *args, command='entry'):
        out = StringIO()
        with redirect_stdout(out):
            code = check.main([command, str(self.old), str(self.new), *args])
        self.output = out.getvalue()
        return code

    def forks(self):
        return self.run_check('--fork', 'jab', 'Jab', '--fork', 'walk', 'WalkForward')

    def change(self, root, filename, edit):
        path = root / filename
        data = json.loads(path.read_text())
        edit(data)
        path.write_text(json.dumps(data))

    @staticmethod
    def jump(data, i=5, who='a'):
        for row in data['rows'][i:]:
            row[who]['joints']['hand_l'][0] += .3

    def travel(self, *args):
        return self.run_check('jab', '--joint', 'hand_l', '--parent', 'chest', *args, command='travel')

    def test_joint_peak_and_witness_in_played_time(self):
        def translate(data):
            for row in data['rows'][5:]:
                for j in ('hand_l', 'chest'):
                    row['b']['joints'][j][0] += .3
        self.change(self.old, 'jab-p2.json', translate)
        self.change(self.new, 'jab-p2.json', lambda d: self.jump(d, 8, 'b'))
        self.assertEqual(0, self.travel('--tick', '20'))
        self.assertIn('P2 b g15 Stand world 300.00->0.00 relative 0.00->0.00', self.output)
        self.assertIn('P2 b g18 Stand world 0.00->300.00 relative 0.00->300.00', self.output)
        for tick in (19, 20, 21):
            self.assertIn(f'P1 a g{tick} Jab', self.output)

    def test_joint_travel_needs_both_matched_takes(self):
        self.assertEqual(2, self.travel('--tick', '10'))  # no previous sample
        self.assertEqual(2, self.travel('--tick', '22'))
        for edit in (lambda d: d.update(player=1), lambda d: d.update(source='other'),
                     lambda d: d['rows'][6]['a'].update(move='different'),
                     lambda d: d['rows'][5]['b'].update(place=[1., 1.]),
                     lambda d: d['rows'][7].update(tick=11),
                     lambda d: d['rows'][7]['a']['joints'].pop('chest'),
                     lambda d: d['rows'][7]['b']['joints'].update(hand_l=[0., float('nan'), 0.])):
            path = self.new/'jab-p2.json'
            prior = path.read_bytes()
            self.change(self.new, path.name, edit)
            self.assertEqual(2, self.travel())
            self.assertNotIn('P1 a g', self.output)
            path.write_bytes(prior)
        path.unlink()
        self.assertEqual(2, self.travel())

    def test_better_jab_hides_jump_on_other_press(self):
        self.change(self.old, 'jab-p1.json', self.jump)
        self.assertEqual(0, self.forks())
        self.assertIn('first 300.00->0.00', self.output)
        self.change(self.new, 'walk-p2.json', self.jump)
        self.assertEqual(3, self.forks())
        self.assertIn('LOOK walk P2 g15 a Stand->WalkForward a.hand_l first 0.00->300.00', self.output)

    def test_stop_on_other_fighter_and_missing_seat(self):
        self.change(self.new, 'stop-p1.json', lambda d: self.jump(d, who='b'))
        self.assertEqual(3, self.run_check('--stop', 'stop'))
        self.assertIn('g15 b walk->Stand b.hand_l', self.output)
        (self.new / 'stop-p2.json').unlink()
        self.assertEqual(2, self.run_check('--stop', 'stop'))
        self.assertEqual(2, self.run_check('--stop', 'jab'))

    def test_equal_peak_moved_to_last_sample(self):
        self.change(self.old, 'jab-p1.json', self.jump)
        self.change(self.new, 'jab-p1.json', lambda d: self.jump(d, 10))
        self.assertEqual(3, self.forks())
        self.assertIn('peak 300.00@15->300.00@20', self.output)

    def test_one_sided_path_and_non_action_are_invalid(self):
        for name, action in [(str(self.old / 'walk'), 'WalkForward'), ('stop', 'Stand')]:
            with self.subTest(name=name), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as exc:
                self.run_check('--fork', 'jab', 'Jab', '--fork', name, action)
            self.assertEqual(2, exc.exception.code)

    def test_one_build_can_change_guard_but_branches_must_share_history(self):
        self.change(self.new, 'walk-p2.json', lambda d: self.jump(d, 0, 'b'))
        self.assertEqual(2, self.forks())
        self.assertIn('different approach', self.output)
        self.change(self.new, 'jab-p2.json', lambda d: self.jump(d, 0, 'b'))
        self.assertEqual(0, self.forks())

    def test_missing_evidence(self):
        path = self.new / 'walk-p1.json'
        original = path.read_text()
        for edit in (lambda d: d.update(player=2), lambda d: d.update(press=10),
                     lambda d: d.update(checkout='unrelated'), lambda d: d.update(case='other'),
                     lambda d: d['rows'][5]['a'].update(action='Stand'),
                     lambda d: d['rows'][6]['b'].update(place=[.1, 0]),
                     lambda d: d['rows'][6].update(tick=55),
                     lambda d: d['rows'][7]['b']['joints'].update(foot_l=[0, float('nan'), 0])):
            with self.subTest(edit=edit):
                path.write_text(original)
                self.change(self.new, path.name, edit)
                self.assertEqual(2, self.forks())
        path.write_text(original)
        for root in (self.old, self.new):
            self.change(root, path.name, lambda d: d.update(rows=d['rows'][:10]))
        self.assertEqual(2, self.forks())


if __name__ == '__main__':
    unittest.main()
