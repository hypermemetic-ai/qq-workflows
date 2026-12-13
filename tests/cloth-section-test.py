import math
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from cloth_section import Section, compare


class Sleeve(unittest.TestCase):
    def setUp(self):
        t = np.linspace(0, 2 * math.pi, 48, endpoint=False)
        ring = np.column_stack((np.cos(t), np.sin(t), np.zeros_like(t)))
        self.vertices = np.vstack((ring - [0, 0, 1], ring + [0, 0, 3]))
        self.edges = np.arange(96).reshape(2, 48).T
        self.axis = [0, 0, 1]
        self.origin = [0, 0, 0]
        self.section = Section.bind(self.vertices, self.edges, self.origin, self.axis)

    def width(self, vertices, section=None):
        return (section or self.section).measure(vertices, self.origin, self.axis, max_gap=30).width

    def test_rotation_translation_and_scale(self):
        base = self.width(self.vertices)
        self.assertAlmostEqual(base, 96 * math.sin(math.pi / 48) / math.pi)
        rotation = np.array([[.6, 0, -.8], [.8, 0, .6], [0, -1, 0]])
        moved = 3 * self.vertices @ rotation + [20, 30, 40]
        result = self.section.measure(moved, [20, 30, 40], [0, -1, 0], max_gap=30)
        self.assertAlmostEqual(result.width, 3 * base)
        self.assertAlmostEqual(result.gap_degrees, 7.5)

    def test_uses_original_material_when_plane_moves(self):
        output = self.vertices.copy()
        output[48:, :2] *= 2
        output[:, 2] += 10
        self.assertAlmostEqual(self.width(output), 1.25 * self.width(self.vertices))

    def test_duplicate_edges_and_shared_endpoints(self):
        e = np.vstack((self.edges, self.edges[:, ::-1]))
        cut = Section.bind(self.vertices, e, [0, 0, 3], self.axis)
        self.assertEqual(len(cut.ends), 48)
        reverse = Section.bind(self.vertices, e, [0, 0, 3], [0, 0, -1])
        self.assertEqual(len(reverse.ends), 48)
        self.assertAlmostEqual(self.width(self.vertices, cut), self.width(self.vertices))

    def test_exclude_returning_limb(self):
        both = np.vstack((self.vertices, self.vertices + [3, 0, 0]))
        chosen = Section.bind(both, np.vstack((self.edges, self.edges + 96)), self.origin,
                              self.axis, keep=lambda points: points[:, 0] < 1.5)
        self.assertAlmostEqual(self.width(both, chosen), self.width(self.vertices))

    def test_reject_missing_arc_changed_count_or_invalid_data(self):
        broken = Section.bind(self.vertices, self.edges[8:], self.origin, self.axis)
        with self.assertRaisesRegex(ValueError, "degree gap"):
            self.width(self.vertices, broken)
        with self.assertRaises(ValueError):
            self.width(self.vertices[:-1])
        with self.assertRaises(ValueError):
            self.section.measure(self.vertices, self.origin, self.origin, max_gap=30)
        with self.assertRaises(ValueError):
            Section.bind(self.vertices, [[-1, 2]], self.origin, self.axis)
        self.vertices[2, 0] = np.nan
        with self.assertRaises(ValueError):
            self.width(self.vertices)


class Timings(unittest.TestCase):
    def compare(self, values, pictures):
        return compare(values, guard=(0, 2), engaged=(3, 6), returned=(6, 8), pictures=pictures)

    def test_same_endpoints_hide_transient_and_plateau(self):
        data = self.compare([200, 200, 250, 230, 230, 230, 200, 200], [0, 1, 3, 3, 5, 7])
        self.assertEqual(data["ticks"]["growth"], (1, 2, 50))
        self.assertEqual(data["pictures"]["growth"], (1, 2, 30))
        self.assertEqual(data["pictures"]["shrink"], (4, 5, -30))
        self.assertEqual(data["pictures"]["engaged"], 230)
        self.assertEqual(data["pictures"]["returned"], 200)
        self.assertIsNone(self.compare([200] * 8, [0, 3, 7])["pictures"]["growth"])

    def test_reject_incomplete_traces_and_invalid_clock(self):
        for pictures in ([0, 1], [0, 5, 4, 6], [0, 4, 8], [0, 4, -1], [0, 4.2, 7], [0, 0]):
            with self.subTest(pictures=pictures), self.assertRaises(ValueError):
                self.compare([200] * 8, pictures)
        with self.assertRaises(ValueError):
            self.compare([np.nan] + [200] * 7, [0, 4, 7])


if __name__ == "__main__":
    unittest.main()
