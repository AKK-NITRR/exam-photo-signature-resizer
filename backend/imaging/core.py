"""Image pipeline: orientation fix, face-aware crop, signature trim, exact resize,
and JPEG compression into a KB window. No AWS dependencies.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from typing import Any

from PIL import Image, ImageFilter, ImageOps

from .specs import DocSpec

# Reject decompression bombs early (≈ 50 MP is far beyond any phone photo).
Image.MAX_IMAGE_PIXELS = 50_000_000

# Pixel box as (left, top, right, bottom); may extend outside the image.
Box = tuple[int, int, int, int]


class ProcessingError(Exception):
    """The image cannot be turned into a compliant file; message is user-facing."""


@dataclass
class ProcessResult:
    data: bytes
    width: int
    height: int
    size_bytes: int
    quality: int
    warnings: list[str] = field(default_factory=list)

    @property
    def size_kb(self) -> float:
        return round(self.size_bytes / 1024, 1)


# ---------------------------------------------------------------- loading

def load_image(data: bytes, background: tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    """Decode bytes, apply EXIF orientation, flatten transparency onto background."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Image.DecompressionBombError as exc:
        raise ProcessingError("Image is too large. Please upload a smaller photo.") from exc
    except Exception as exc:  # PIL raises many types for corrupt input
        raise ProcessingError("Could not read the image. Upload a JPEG or PNG file.") from exc

    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, background)
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        return canvas
    return img.convert("RGB")


def to_detection_jpeg(img: Image.Image, max_side: int = 1600) -> bytes:
    """Upright, downscaled JPEG for Rekognition (Bytes limit is 5 MB).

    Sending the already-rotated pixels keeps Rekognition's normalised bounding box in
    the same coordinate space as the image we crop.
    """
    small = img.copy()
    small.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=90)
    return buf.getvalue()


# ---------------------------------------------------------------- geometry

def face_crop_box(image_size: tuple[int, int],
                  face_box: tuple[float, float, float, float],
                  spec: DocSpec) -> Box:
    """Crop box (pixels) in the spec's aspect ratio framed around the face.

    face_box is normalised (left, top, width, height) as Rekognition returns it.
    The face takes `face_height_ratio` of the output height, its centre sits at
    `face_center_y` (slightly above middle), and at least `min_headroom_ratio`
    face-heights are kept above it so the head is never cut off.
    """
    img_w, img_h = image_size
    fl, ft, fw, fh = face_box
    fx, fy, fw, fh = fl * img_w, ft * img_h, fw * img_w, fh * img_h
    if fw <= 0 or fh <= 0:
        raise ProcessingError("Invalid face box.")

    crop_h = fh / spec.face_height_ratio
    crop_w = crop_h * spec.aspect
    # Very wide output aspects could clip the ears: keep 30% side margin at least.
    if crop_w < fw * 1.6:
        crop_w = fw * 1.6
        crop_h = crop_w / spec.aspect

    cx, cy = fx + fw / 2, fy + fh / 2
    left = cx - crop_w / 2
    top = cy - spec.face_center_y * crop_h

    max_top = fy - spec.min_headroom_ratio * fh
    if top > max_top:
        top = max_top
    # Keep the chin plus a little neck inside the frame.
    min_bottom = fy + fh * 1.15
    if top + crop_h < min_bottom:
        crop_h = min_bottom - top
        crop_w = crop_h * spec.aspect
        left = cx - crop_w / 2

    return (round(left), round(top), round(left + crop_w), round(top + crop_h))


def crop_with_padding(img: Image.Image, box: Box, background: tuple[int, int, int],
                      kind: str = "photo") -> tuple[Image.Image, list[str]]:
    """Crop `box`; any part outside the image is filled with `background`."""
    left, top, right, bottom = box
    w, h = right - left, bottom - top
    if w <= 0 or h <= 0:
        raise ProcessingError("Crop area is empty.")

    src = (max(left, 0), max(top, 0), min(right, img.width), min(bottom, img.height))
    if src[0] >= src[2] or src[1] >= src[3]:
        raise ProcessingError("Crop area is outside the image.")

    warnings: list[str] = []
    if src == box:
        return img.crop(box), warnings

    canvas = Image.new("RGB", (w, h), background)
    canvas.paste(img.crop(src), (src[0] - left, src[1] - top))

    sides = [name for name, pad in (
        ("top", src[1] - top), ("bottom", bottom - src[3]),
        ("left", src[0] - left), ("right", right - src[2]),
    ) if pad > 0.02 * (h if name in ("top", "bottom") else w)]
    if sides and kind == "photo":
        warnings.append(
            "Background colour was added at the " + ", ".join(sides) +
            " because the photo is cropped too tightly. A photo with more space "
            "around your head will look better.")
    elif sides:
        warnings.append(
            "Blank space was added at the " + ", ".join(sides) +
            " because the crop box went past the edge of the image.")
    return canvas, warnings


def fit_to_aspect(img: Image.Image, aspect: float,
                  background: tuple[int, int, int]) -> Image.Image:
    """Pad (never stretch or cut) so width/height == aspect, content centred."""
    w, h = img.size
    if abs(w / h - aspect) < 1e-3:
        return img
    if w / h > aspect:
        new_w, new_h = w, round(w / aspect)
    else:
        new_w, new_h = round(h * aspect), h
    canvas = Image.new("RGB", (new_w, new_h), background)
    canvas.paste(img, ((new_w - w) // 2, (new_h - h) // 2))
    return canvas


def manual_box(crop: dict[str, Any]) -> Box:
    """Box from a {x, y, width, height} dict (pixels, as react-easy-crop reports)."""
    x, y = round(float(crop["x"])), round(float(crop["y"]))
    return (x, y, x + round(float(crop["width"])), y + round(float(crop["height"])))


def trim_signature(img: Image.Image, margin_ratio: float = 0.08) -> tuple[Image.Image, list[str]]:
    """Crop to the ink, ignoring paper colour, faint shadows and specks."""
    gray = ImageOps.autocontrast(img.convert("L"), cutoff=1)
    # Ink = clearly darker than paper; median filter removes isolated noise pixels.
    ink = gray.point(lambda p: 255 if p < 140 else 0).filter(ImageFilter.MedianFilter(3))
    bbox = ink.getbbox()
    if bbox is None:
        return img, ["No signature ink detected. Sign with a dark pen on white paper."]

    l, t, r, b = bbox
    mx, my = round((r - l) * margin_ratio) + 2, round((b - t) * margin_ratio) + 2
    box = (max(l - mx, 0), max(t - my, 0), min(r + mx, img.width), min(b + my, img.height))
    return img.crop(box), []


def resize_exact(img: Image.Image, width: int, height: int) -> Image.Image:
    if img.size == (width, height):
        return img
    return img.resize((width, height), Image.Resampling.LANCZOS)


# ---------------------------------------------------------------- compression

def _encode(img: Image.Image, quality: int, dpi: int | None) -> bytes:
    buf = io.BytesIO()
    kwargs: dict[str, Any] = {"quality": quality, "optimize": True}
    if quality >= 90:
        kwargs["subsampling"] = 0  # 4:4:4 keeps text/edges crisp at high quality
    if dpi:
        kwargs["dpi"] = (dpi, dpi)
    try:
        img.save(buf, "JPEG", **kwargs)
    except OSError:
        # optimize=True makes Pillow guess a w*h-byte buffer; detailed small images
        # (e.g. a 140×60 signature at high quality) can exceed it. Retry plain.
        buf = io.BytesIO()
        kwargs["optimize"] = False
        img.save(buf, "JPEG", **kwargs)
    return buf.getvalue()


def kb_window(min_kb: float, max_kb: float) -> tuple[int, int]:
    """Byte limits that pass whether a portal counts 1 KB as 1000 or 1024 bytes."""
    return int(min_kb * 1024), int(max_kb * 1000)


def pad_jpeg(data: bytes, target_bytes: int) -> bytes:
    """Grow a JPEG to exactly target_bytes with COM (comment) segments.

    Decoders skip COM segments, so the pixels are unchanged and the file stays a valid
    JPEG. Small, plain images (a 140×60 signature is ~2–3 KB even at quality 100) can
    otherwise never reach a portal's minimum file size.
    """
    if target_bytes <= len(data):
        return data
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    pos = 2
    if data[2:4] == b"\xff\xe0":  # JFIF APP0 must stay directly after SOI
        pos = 4 + int.from_bytes(data[4:6], "big")
    need = target_bytes - len(data)
    segments = []
    while need > 0:
        # A segment is 4 bytes of header + payload; payload is at most 65533 bytes.
        # Never leave a remainder smaller than one header.
        payload = min(need - 4, 65533)
        if 0 < need - (payload + 4) < 4:
            payload -= 4
        payload = max(payload, 0)
        segments.append(b"\xff\xfe" + (payload + 2).to_bytes(2, "big") + b"\x00" * payload)
        need -= payload + 4
    return data[:pos] + b"".join(segments) + data[pos:]


def compress_to_range(img: Image.Image, min_kb: float, max_kb: float,
                      dpi: int | None = None) -> tuple[bytes, int, list[str]]:
    """Highest JPEG quality whose size fits under max_kb; pad up to min_kb if needed."""
    min_bytes, max_bytes = kb_window(min_kb, max_kb)
    best: tuple[bytes, int] | None = None
    lo, hi = 5, 100  # 100 + 4:4:4 adds real detail when the minimum is hard to reach
    while lo <= hi:  # binary search: size grows monotonically (enough) with quality
        q = (lo + hi) // 2
        data = _encode(img, q, dpi)
        if len(data) <= max_bytes:
            best, lo = (data, q), q + 1
        else:
            hi = q - 1

    if best is None:
        raise ProcessingError(
            f"Cannot compress below {max_kb:g} KB at {img.width}×{img.height} px.")

    data, quality = best
    warnings: list[str] = []
    if len(data) < min_bytes:
        # Land a little above the minimum (≈1 KB, or a tenth of the window if narrower)
        # so rounding on the portal side can't push it under.
        margin = min(1024, (max_bytes - min_bytes) // 10)
        data = pad_jpeg(data, min(min_bytes + margin, max_bytes))
    return data, quality, warnings


# ---------------------------------------------------------------- pipelines

def _finish(img: Image.Image, spec: DocSpec, warnings: list[str]) -> ProcessResult:
    img = resize_exact(img, spec.width, spec.height)
    data, quality, w = compress_to_range(img, spec.min_kb, spec.max_kb, spec.dpi)
    return ProcessResult(data, spec.width, spec.height, len(data), quality, warnings + w)


def process_photo(img: Image.Image, spec: DocSpec,
                  face_box: tuple[float, float, float, float] | None = None,
                  manual_crop: dict[str, Any] | None = None) -> ProcessResult:
    """Manual crop wins; else face-aware crop; else centre crop (with a warning)."""
    warnings: list[str] = []
    if manual_crop:
        box = manual_box(manual_crop)
    elif face_box:
        box = face_crop_box(img.size, face_box, spec)
    else:
        # Largest centred box of the right aspect.
        w = min(img.width, round(img.height * spec.aspect))
        h = round(w / spec.aspect)
        left, top = (img.width - w) // 2, (img.height - h) // 2
        box = (left, top, left + w, top + h)
        warnings.append("Face was not used for cropping; check the framing or adjust manually.")

    cropped, pad_warnings = crop_with_padding(img, box, spec.background)
    cropped = fit_to_aspect(cropped, spec.aspect, spec.background)
    return _finish(cropped, spec, warnings + pad_warnings)


def process_signature(img: Image.Image, spec: DocSpec,
                      manual_crop: dict[str, Any] | None = None) -> ProcessResult:
    if manual_crop:
        img, warnings = crop_with_padding(img, manual_box(manual_crop), spec.background,
                                          kind="signature")
    else:
        img, warnings = trim_signature(img)
    img = fit_to_aspect(img, spec.aspect, spec.background)
    return _finish(img, spec, warnings)
