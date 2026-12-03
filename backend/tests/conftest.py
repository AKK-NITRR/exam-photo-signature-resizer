"""Shared fixtures: synthetic sample images with known geometry.

Real faces aren't needed for crop/compression logic — we draw a "face" ellipse at a
known place and hand its box to the code exactly as Rekognition would.
"""
from __future__ import annotations

import io
import random
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from imaging.specs import DocSpec, load_exam_specs

ROOT = Path(__file__).resolve().parents[2]
SKIN = (224, 172, 140)


def textured_background(size, seed=1, base=(200, 205, 210), spread=25):
    """Noisy image so JPEG sizes behave like a real photo, not a flat colour."""
    rnd = random.Random(seed)
    img = Image.new("RGB", size)
    img.putdata([tuple(min(255, max(0, c + rnd.randint(-spread, spread))) for c in base)
                 for _ in range(size[0] * size[1])])
    return img


def portrait(size=(600, 800), face=(0.35, 0.25, 0.30, 0.30), seed=1):
    """Return (image, normalised face box). face = (left, top, width, height)."""
    img = textured_background(size, seed)
    w, h = size
    l, t, fw, fh = face
    box_px = (l * w, t * h, (l + fw) * w, (t + fh) * h)
    draw = ImageDraw.Draw(img)
    draw.ellipse(box_px, fill=SKIN)
    # eyes, so the face isn't uniform
    ex = (box_px[2] - box_px[0]) * 0.2
    ey = box_px[1] + (box_px[3] - box_px[1]) * 0.4
    for cx in (box_px[0] + ex * 1.5, box_px[2] - ex * 1.5):
        draw.ellipse((cx - 8, ey - 5, cx + 8, ey + 5), fill=(40, 30, 30))
    return img, face


def to_bytes(img, fmt="JPEG", **kwargs):
    buf = io.BytesIO()
    img.save(buf, fmt, **kwargs)
    return buf.getvalue()


@pytest.fixture
def photo_spec():
    return DocSpec(width=200, height=230, min_kb=20, max_kb=50)


@pytest.fixture
def signature_spec():
    return DocSpec(width=140, height=60, min_kb=1, max_kb=20)


@pytest.fixture
def exam_specs():
    return load_exam_specs(ROOT / "data" / "exam_specs.json")


@pytest.fixture
def signature_image():
    """White paper with a dark scribble offset to the lower right, plus faint specks."""
    img = Image.new("RGB", (800, 500), (245, 243, 238))
    draw = ImageDraw.Draw(img)
    draw.line([(420, 330), (480, 280), (530, 350), (600, 290), (680, 340)],
              fill=(20, 20, 60), width=6)
    draw.line([(430, 360), (690, 365)], fill=(20, 20, 60), width=4)
    for x, y in [(50, 50), (700, 60), (100, 450)]:
        img.putpixel((x, y), (120, 120, 120))  # isolated noise, must be ignored
    return img


def face_detail(left=0.35, top=0.25, width=0.3, height=0.3, **overrides):
    """A Rekognition FaceDetail dict with good defaults."""
    face = {
        "BoundingBox": {"Left": left, "Top": top, "Width": width, "Height": height},
        "Confidence": 99.9,
        "EyesOpen": {"Value": True, "Confidence": 98.0},
        "Sunglasses": {"Value": False, "Confidence": 99.0},
        "Pose": {"Roll": 1.0, "Yaw": -2.0, "Pitch": 3.0},
        "Quality": {"Brightness": 70.0, "Sharpness": 80.0},
    }
    face.update(overrides)
    return face
