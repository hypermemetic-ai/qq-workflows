"""Run with the same OpenCV environment as tools/film_detail.py."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from film_detail import detail


class DetailTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "two views.mkv"
        video = cv2.VideoWriter(str(self.path), cv2.VideoWriter_fourcc(*"FFV1"), 120, (120, 60))
        self.assertTrue(video.isOpened())
        y, x = np.mgrid[:60, :120]
        self.frames = [np.dstack((x, y, x*0 + i)).astype(np.uint8) for i in range(8)]
        for frame in self.frames:
            video.write(frame)
        video.release()

    def test_same_film_frame_per_column_without_rescaling(self):
        indices = [0, 2, 3, 7]
        result = detail(self.path, indices, [(1, 3, 94, 21), (7, 33, 92, 24)])
        for col, frame in enumerate(indices):
            left = col * 96
            np.testing.assert_array_equal(result[24:45, left:left+94], self.frames[frame][3:24, 1:95])
            np.testing.assert_array_equal(result[47:71, left:left+92], self.frames[frame][33:57, 7:99])

    def test_full_frame(self):
        np.testing.assert_array_equal(detail(self.path, [6], None)[24:84, :120], self.frames[6])

    def test_missing_or_ambiguous_frames(self):
        for frames in ([], [-1], [1, 1], [3, 2], [1, 8]):
            with self.subTest(frames=frames), self.assertRaises(ValueError):
                detail(self.path, frames, None)

    def test_bad_boxes(self):
        for box in [(-1, 0, 10, 12), (0, 1, 120, 60), (109, 2, 12, 20), (0, 0, 0, 42)]:
            with self.subTest(box=box), self.assertRaises(ValueError):
                detail(self.path, [1], [box])


if __name__ == "__main__":
    unittest.main()
