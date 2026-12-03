import io

import pytest
from PIL import Image

from conftest import textured_background
from imaging.core import ProcessingError, compress_to_range, kb_window, pad_jpeg


def test_kb_window_is_safe_for_both_kb_definitions():
    lo, hi = kb_window(20, 50)
    assert lo == 20 * 1024 and hi == 50 * 1000


@pytest.mark.parametrize("min_kb,max_kb", [(20, 50), (10, 20), (5, 12), (50, 100)])
def test_size_lands_inside_window(min_kb, max_kb):
    img = textured_background((300, 350), spread=40)
    data, quality, warnings = compress_to_range(img, min_kb, max_kb)
    lo, hi = kb_window(min_kb, max_kb)
    assert lo <= len(data) <= hi, (len(data), quality)
    assert warnings == []
    assert Image.open(io.BytesIO(data)).format == "JPEG"


def test_picks_highest_quality_that_fits():
    img = textured_background((300, 350), spread=40)
    data, quality, _ = compress_to_range(img, 1, 30)
    if quality < 100:
        bigger = io.BytesIO()
        img.save(bigger, "JPEG", quality=quality + 1, optimize=True,
                 **({"subsampling": 0} if quality + 1 >= 90 else {}))
        assert len(bigger.getvalue()) > 30 * 1000


def test_flat_image_is_padded_up_to_minimum():
    img = Image.new("RGB", (200, 230), (255, 255, 255))
    data, quality, warnings = compress_to_range(img, 20, 50)
    lo, hi = kb_window(20, 50)
    assert quality == 100
    assert lo <= len(data) <= hi
    assert warnings == []
    out = Image.open(io.BytesIO(data))
    out.load()
    assert out.size == (200, 230) and out.format == "JPEG"


def test_tiny_signature_reaches_minimum():
    img = Image.new("RGB", (140, 60), (255, 255, 255))
    data, _, warnings = compress_to_range(img, 10, 20)
    lo, hi = kb_window(10, 20)
    assert lo <= len(data) <= hi and warnings == []


@pytest.mark.parametrize("target", [5000, 5003, 70000, 140000])
def test_pad_jpeg_keeps_pixels_and_hits_target(target):
    img = textured_background((60, 40), spread=30)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90, dpi=(200, 200))
    raw = buf.getvalue()
    padded = pad_jpeg(raw, target)
    assert len(padded) == target
    a, b = Image.open(io.BytesIO(raw)), Image.open(io.BytesIO(padded))
    assert a.tobytes() == b.tobytes()
    assert b.info.get("dpi") == (200, 200)  # JFIF header still first


def test_pad_jpeg_never_shrinks():
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "JPEG")
    assert pad_jpeg(buf.getvalue(), 10) == buf.getvalue()


def test_impossible_maximum_raises():
    img = textured_background((800, 800), spread=80)
    with pytest.raises(ProcessingError, match="Cannot compress"):
        compress_to_range(img, 0, 2)


def test_dpi_written_when_requested():
    img = textured_background((100, 100))
    data, _, _ = compress_to_range(img, 0, 50, dpi=200)
    assert Image.open(io.BytesIO(data)).info.get("dpi") == (200, 200)
