"""Regenerate the derived sample frames from samples/face.jpg.

    python samples/make_fixtures.py

These two frames stand in for the two gate situations the pipeline must tell
apart: the enrolled person seen from a different angle on a worse camera, and a
frame with nobody in it. They are committed so the vision tests and the demo run
without a camera.
"""

import sys
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "face.jpg"
TRANSFORMED = HERE / "gate-frame-transformed.jpg"
EMPTY = HERE / "no-face.jpg"


def main() -> int:
    image = cv2.imread(str(SOURCE))
    if image is None:
        print(f"missing {SOURCE}", file=sys.stderr)
        return 1

    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), -7.0, 0.85)
    rotated = cv2.warpAffine(image, matrix, (width, height), borderValue=(0, 0, 0))
    # -7 deg and 0.85 scale: the same face, a different pose and distance.
    cv2.imwrite(str(TRANSFORMED), rotated, [cv2.IMWRITE_JPEG_QUALITY, 72])

    blank = np.full((720, 1280, 3), 200, np.uint8)
    blank[300:500, 500:800] = 40
    cv2.imwrite(str(EMPTY), blank)

    print(f"wrote {TRANSFORMED.name} and {EMPTY.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
