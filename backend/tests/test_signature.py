import io

from PIL import Image

from imaging.core import process_signature, trim_signature


def ink_bbox(img):
    return img.convert("L").point(lambda p: 255 if p < 128 else 0).getbbox()


def test_trim_removes_whitespace_and_ignores_specks(signature_image):
    trimmed, warnings = trim_signature(signature_image)
    assert warnings == []
    # ink spans x 420–690, y 280–365; specks at the corners must not widen the crop
    assert trimmed.width < 360 and trimmed.height < 140


def test_signature_output_exact_and_centred(signature_image, signature_spec):
    res = process_signature(signature_image, signature_spec)
    out = Image.open(io.BytesIO(res.data))
    assert out.size == (140, 60) and out.format == "JPEG"
    l, t, r, b = ink_bbox(out)
    # ink roughly centred horizontally and fills most of the width or height
    assert abs((l + r) / 2 - 70) < 8
    assert (r - l) > 100 or (b - t) > 40


def test_blank_page_warns(signature_spec):
    res = process_signature(Image.new("RGB", (400, 200), (255, 255, 255)), signature_spec)
    assert any("No signature ink" in w for w in res.warnings)
    assert (res.width, res.height) == (140, 60)


def test_grey_paper_photo_of_signature(signature_spec):
    # Phone photo of paper: grey background, slight gradient
    img = Image.new("RGB", (600, 300))
    img.putdata([(150 + x // 20, 150 + x // 20, 150 + x // 20)
                 for y in range(300) for x in range(600)])
    for x in range(200, 400):
        for y in range(140, 150):
            img.putpixel((x, y), (30, 30, 30))
    trimmed, warnings = trim_signature(img)
    assert warnings == []
    assert trimmed.width < 260 and trimmed.height < 40
