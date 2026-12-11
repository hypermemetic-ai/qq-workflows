"""See adjacent moments from a local film at native resolution. Requires OpenCV and NumPy."""
import argparse
from pathlib import Path

import cv2
import numpy as np


def detail(film, frames, boxes):
    if not film.is_file():
        raise ValueError(f"expected a local film: {film}")
    if not frames or frames[0] < 0 or frames != sorted(set(frames)):
        raise ValueError("give increasing, zero-based frame numbers")

    # Decode once in presentation order. Seeking by nominal fps can miss the chosen picture.
    video = cv2.VideoCapture(str(film.resolve()), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
    try:
        if not video.isOpened():
            raise ValueError(f"cannot open {film}")
        index = -1
        for col, wanted in enumerate(frames):
            while index < wanted:
                if not video.grab():
                    raise ValueError(f"missing frame {wanted}, last decoded frame was {index}")
                index += 1
            ok, picture = video.retrieve()
            if not ok:
                raise ValueError(f"cannot read frame {index}")
            if col == 0:
                height, width = picture.shape[:2]
                boxes = boxes or [(0, 0, width, height)]
                for x, y, w, h in boxes:
                    if min(x, y) < 0 or min(w, h) < 1 or x+w > width or y+h > height:
                        raise ValueError(f"crop {(x, y, w, h)} outside {width} x {height}")
                stride = max(88, max(w for _, _, w, _ in boxes)) + 2
                rows = 24 + sum(h + 2 for _, _, _, h in boxes)
                if rows * stride * len(frames) > 64_000_000:
                    raise ValueError("sheet exceeds 64 megapixels, use fewer frames or smaller crops")
                sheet = np.full((rows, stride * len(frames), 3), 24, np.uint8)
            if picture.shape[:2] != (height, width):
                raise ValueError(f"picture size changed at frame {index}")
            left = col * stride
            cv2.putText(sheet, f"f{index}", (left+3, 17), cv2.FONT_HERSHEY_SIMPLEX,
                        0.48, (245, 245, 245), 1, cv2.LINE_AA)
            top = 24
            for x, y, w, h in boxes:
                sheet[top:top+h, left:left+w] = picture[y:y+h, x:x+w]
                top += h + 2
        return sheet
    finally:
        video.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("film", type=Path)
    parser.add_argument("output", type=Path, help="new PNG file")
    parser.add_argument("--frames", type=int, nargs="+", required=True, help="zero-based film frames")
    parser.add_argument("--crop", type=int, nargs=4, action="append", metavar=("X", "Y", "W", "H"),
                        help="pixels from top left, repeat for a row per region")
    args = parser.parse_args()
    try:
        if args.output.suffix.lower() != ".png":
            raise ValueError("choose a .png output")
        sheet = detail(args.film, args.frames, args.crop)
        ok, data = cv2.imencode(".png", sheet)
        if not ok:
            raise ValueError("could not encode sheet")
        with args.output.open("xb") as out:
            out.write(data)
    except (ValueError, OSError, cv2.error) as error:
        parser.error(str(error))
