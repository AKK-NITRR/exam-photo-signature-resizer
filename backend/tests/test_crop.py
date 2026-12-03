import pytest
from PIL import Image

from conftest import portrait, to_bytes
from imaging.core import (ProcessingError, crop_with_padding, face_crop_box,
                          fit_to_aspect, load_image, manual_box, process_photo)
from imaging.specs import DocSpec


def test_exif_rotation_is_applied():
    img = Image.new("RGB", (300, 100), (255, 0, 0))
    exif = img.getexif()
    exif[0x0112] = 6  # Orientation: rotate 90° CW to display
    data = to_bytes(img, exif=exif.tobytes())
    assert load_image(data).size == (100, 300)


def test_transparent_png_flattened_on_background():
    img = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    out = load_image(to_bytes(img, "PNG"), background=(255, 255, 255))
    assert out.mode == "RGB" and out.getpixel((5, 5)) == (255, 255, 255)


def test_corrupt_file_gives_friendly_error():
    with pytest.raises(ProcessingError, match="Could not read"):
        load_image(b"not an image")


@pytest.mark.parametrize("face", [
    (0.35, 0.25, 0.30, 0.30),
    (0.10, 0.40, 0.20, 0.22),
    (0.55, 0.15, 0.25, 0.28),
])
def test_face_crop_frames_face(photo_spec, face):
    size = (600, 800)
    l, t, r, b = face_crop_box(size, face, photo_spec)
    fx, fy = face[0] * size[0], face[1] * size[1]
    fw, fh = face[2] * size[0], face[3] * size[1]
    cw, ch = r - l, b - t

    assert cw / ch == pytest.approx(photo_spec.aspect, abs=0.01)
    # face fully inside, with headroom above it
    assert l < fx and r > fx + fw and b > fy + fh
    assert fy - t >= photo_spec.min_headroom_ratio * fh - 1
    # horizontally centred, vertically slightly above centre
    assert (l + r) / 2 == pytest.approx(fx + fw / 2, abs=1)
    face_cy = (fy + fh / 2 - t) / ch
    assert face_cy < 0.5
    # face fills the configured share of height
    assert fh / ch == pytest.approx(photo_spec.face_height_ratio, abs=0.03)


def test_face_near_top_edge_is_padded_not_cut(photo_spec):
    img, face = portrait(face=(0.35, 0.02, 0.30, 0.30))
    box = face_crop_box(img.size, face, photo_spec)
    assert box[1] < 0  # crop extends above the photo
    out, warnings = crop_with_padding(img, box, (255, 255, 255))
    assert out.size == (box[2] - box[0], box[3] - box[1])
    assert out.getpixel((out.width // 2, 2)) == (255, 255, 255)
    assert any("top" in w for w in warnings)


def test_crop_inside_image_has_no_warning():
    img = Image.new("RGB", (100, 100))
    out, warnings = crop_with_padding(img, (10, 10, 50, 60), (255, 255, 255))
    assert out.size == (40, 50) and warnings == []


def test_crop_fully_outside_is_rejected():
    with pytest.raises(ProcessingError):
        crop_with_padding(Image.new("RGB", (100, 100)), (200, 200, 300, 300), (0, 0, 0))


def test_fit_to_aspect_pads_without_stretching():
    img = Image.new("RGB", (100, 100), (0, 0, 0))
    out = fit_to_aspect(img, 2.0, (255, 255, 255))
    assert out.size == (200, 100)
    assert out.getpixel((10, 50)) == (255, 255, 255)
    assert out.getpixel((100, 50)) == (0, 0, 0)


def test_manual_box_from_react_easy_crop():
    assert manual_box({"x": 10.4, "y": 20, "width": 100, "height": 115}) == (10, 20, 110, 135)


@pytest.mark.parametrize("size", [(600, 800), (3000, 4000), (800, 600)])
def test_process_photo_exact_output(photo_spec, size):
    img, face = portrait(size=(min(size[0], 900), min(size[1], 1200)))
    img = img.resize(size)
    res = process_photo(img, photo_spec, face_box=face)
    out = Image.open(__import__("io").BytesIO(res.data))
    assert out.format == "JPEG"
    assert out.size == (photo_spec.width, photo_spec.height)
    assert res.size_bytes <= photo_spec.max_kb * 1000


def test_process_photo_without_face_center_crops_with_warning(photo_spec):
    img, _ = portrait()
    res = process_photo(img, photo_spec)
    assert (res.width, res.height) == (200, 230)
    assert res.warnings


def test_manual_crop_overrides_face(photo_spec):
    img, face = portrait()
    res = process_photo(img, photo_spec, face_box=face,
                        manual_crop={"x": 0, "y": 0, "width": 200, "height": 230})
    assert (res.width, res.height) == (200, 230)


def test_square_spec(photo_spec):
    spec = DocSpec(width=350, height=350, min_kb=5, max_kb=300)
    img, face = portrait()
    res = process_photo(img, spec, face_box=face)
    assert (res.width, res.height) == (350, 350)


def test_signature_padding_warning_does_not_mention_photo():
    img = Image.new("RGB", (100, 100), (255, 255, 255))
    _, warnings = crop_with_padding(img, (-30, 10, 90, 60), (255, 255, 255), kind="signature")
    assert warnings and "photo" not in warnings[0].lower()
