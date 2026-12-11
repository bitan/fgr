"""Image boundary tests: everything a client sends is treated as hostile."""

import io

import numpy as np
import pytest
from PIL import Image

from vision.imageops import ImageRejected, crop_with_margin, decode_image, encode_jpeg


def png_bytes(width=200, height=150, colour=(120, 130, 140)) -> bytes:
    image = Image.new("RGB", (width, height), colour)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_decodes_a_png_into_bgr():
    decoded = decode_image(png_bytes())
    assert decoded.format == "PNG"
    assert decoded.width == 200 and decoded.height == 150
    assert decoded.bgr.shape == (150, 200, 3)
    # PNG (120, 130, 140) in RGB becomes BGR 140, 130, 120
    assert list(decoded.bgr[0, 0]) == [140, 130, 120]
    assert decoded.pixels == 30000


def test_rejects_an_empty_payload():
    with pytest.raises(ImageRejected, match="empty"):
        decode_image(b"")


def test_rejects_bytes_that_are_not_an_image():
    with pytest.raises(ImageRejected, match="not a readable image"):
        decode_image(b"<html>definitely not an image</html>")


def test_rejects_an_oversized_byte_payload():
    with pytest.raises(ImageRejected, match="larger than"):
        decode_image(png_bytes(), max_bytes=100)


def test_rejects_a_decompression_bomb():
    # 200x150 is 30,000 pixels; a tighter budget must reject it before decoding.
    with pytest.raises(ImageRejected, match="megapixels"):
        decode_image(png_bytes(), max_pixels=10_000)


def test_rejects_a_tiny_image():
    with pytest.raises(ImageRejected, match="too small"):
        decode_image(png_bytes(20, 20))


def test_applies_exif_orientation():
    image = Image.new("RGB", (120, 80), (200, 200, 200))
    exif = Image.Exif()
    exif[274] = 6                       # rotate 90 degrees clockwise
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)

    decoded = decode_image(buffer.getvalue())
    assert (decoded.width, decoded.height) == (80, 120)


def test_large_frames_are_downscaled_to_the_gate_budget():
    # A 24 MP phone photo is legal input but pointless work: the gate face does
    # not get bigger. Downscaling keeps the aspect ratio and reports the size
    # of the array that is actually returned.
    decoded = decode_image(png_bytes(3200, 2400), max_side=1600)
    assert (decoded.width, decoded.height) == (1600, 1200)
    assert decoded.bgr.shape == (1200, 1600, 3)


def test_small_frames_are_never_upscaled():
    decoded = decode_image(png_bytes(200, 150), max_side=1600)
    assert (decoded.width, decoded.height) == (200, 150)


def test_encode_jpeg_drops_metadata():
    image = Image.new("RGB", (120, 80), (10, 20, 30))
    exif = Image.Exif()
    exif[274] = 6                        # orientation
    exif[271] = "FaceGate"               # Make
    exif[306] = "2026:01:01 00:00:00"    # DateTime: metadata we do not want to keep
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    assert dict(Image.open(io.BytesIO(buffer.getvalue())).getexif()) != {}

    stripped = encode_jpeg(decode_image(buffer.getvalue()).bgr)
    assert dict(Image.open(io.BytesIO(stripped)).getexif()) == {}


def test_crop_with_margin_stays_inside_the_image():
    image = np.zeros((100, 100, 3), dtype=np.uint8)
    crop = crop_with_margin(image, (10, 10, 40, 40), margin=0.5)
    assert crop.shape[0] <= 100 and crop.shape[1] <= 100
    assert crop.size > 0


def test_crop_with_margin_rejects_a_box_outside_the_image():
    image = np.zeros((100, 100, 3), dtype=np.uint8)
    with pytest.raises(ImageRejected):
        crop_with_margin(image, (200, 200, 200, 200))
