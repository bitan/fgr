"""Image handling at the trust boundary.

Everything a client sends is hostile until proven otherwise, so decoding is
narrow on purpose:

  * the byte budget and the pixel budget are both enforced, because a 2 MB
    JPEG can decompress into a 4 GB bitmap (the classic decompression bomb);
  * the format is decided by the decoder, not by the extension or the
    Content-Type header;
  * EXIF orientation is applied, so a portrait phone photo is not sideways
    when the landmarks are computed;
  * re-encoding strips metadata, which is how GPS coordinates from a student's
    phone stop travelling into an enrolment record.

Controls C16 (input validation) and C24 (retention/data minimisation) in the
security table both land here.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 10 * 1024 * 1024          # matches FACEGATE_MAX_BODY
MAX_PIXELS = 24_000_000               # 24 MP: a 6000x4000 photo, with headroom
MIN_SIDE = 64                         # smaller than this and there is no face to find
# A gate camera is fixed: the face of the person at the barrier is large in the
# frame, so a 24 MP upload buys nothing but decode time. Downscaling first cuts
# decode+detect latency roughly fourfold on phone photos.
MAX_SIDE = 1600


class ImageRejected(ValueError):
    """Raised with a reason a client may see; never leaks internals."""


@dataclass(frozen=True)
class DecodedImage:
    bgr: np.ndarray          # HxWx3 uint8, OpenCV channel order
    width: int
    height: int
    format: str
    bytes_in: int

    @property
    def pixels(self) -> int:
        return self.width * self.height


def decode_image(data: bytes, max_bytes: int = MAX_BYTES,
                 max_pixels: int = MAX_PIXELS,
                 max_side: int = MAX_SIDE) -> DecodedImage:
    if not data:
        raise ImageRejected("empty payload")
    if len(data) > max_bytes:
        raise ImageRejected(f"image is larger than {max_bytes // (1024 * 1024)} MB")

    try:
        with Image.open(io.BytesIO(data)) as probe:
            format_name = (probe.format or "unknown").upper()
            stored_width, stored_height = probe.size
            if stored_width * stored_height > max_pixels:
                raise ImageRejected(
                    f"image is {stored_width}x{stored_height}; the limit is "
                    f"{max_pixels // 1_000_000} megapixels"
                )
            if min(stored_width, stored_height) < MIN_SIDE:
                raise ImageRejected(
                    f"image is {stored_width}x{stored_height}; too small to contain a face"
                )
            # Orientation must be applied before anything reads the dimensions,
            # or a portrait phone photo reports its rotated size while holding
            # the rotated pixels - which silently breaks every bbox downstream.
            oriented = ImageOps.exif_transpose(probe).convert("RGB")
            width, height = oriented.size
            if max_side and max(width, height) > max_side:
                scale = max_side / max(width, height)
                oriented = oriented.resize((max(1, round(width * scale)),
                                            max(1, round(height * scale))),
                                           Image.BICUBIC)
                width, height = oriented.size
            array = np.asarray(oriented, dtype=np.uint8)
    except ImageRejected:
        raise
    except (UnidentifiedImageError, OSError) as exc:
        raise ImageRejected("not a readable image (JPEG, PNG or WebP)") from exc

    return DecodedImage(bgr=array[:, :, ::-1].copy(), width=width, height=height,
                        format=format_name, bytes_in=len(data))


def encode_jpeg(bgr: np.ndarray, quality: int = 90) -> bytes:
    """Re-encode for storage: new container, no EXIF, no thumbnail, no GPS."""
    image = Image.fromarray(bgr[:, :, ::-1], mode="RGB")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality, optimize=True)
    return buffer.getvalue()


def crop_with_margin(bgr: np.ndarray, bbox, margin: float = 0.35) -> np.ndarray:
    """Crop a face box with margin, clipped to the image."""
    height, width = bgr.shape[:2]
    x1, y1, x2, y2 = bbox
    side = max(x2 - x1, y2 - y1)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    half = side * (0.5 + margin)
    left = int(max(0, cx - half))
    top = int(max(0, cy - half))
    right = int(min(width, cx + half))
    bottom = int(min(height, cy + half))
    if right <= left or bottom <= top:
        raise ImageRejected("face box is outside the image")
    return bgr[top:bottom, left:right].copy()
