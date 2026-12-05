"""Document specification model (exams, passport/visa, ID cards).

Specs live in DynamoDB (ExamSpecs table) in production and in data/exam_specs.json
locally. Both use the same camelCase JSON shape, parsed here into DocSpec.
A service may accept only a photo or only a signature; the other key is omitted.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

DOC_TYPES = ("photo", "signature")
CATEGORIES = ("exam", "passport_visa", "id")
# How each service's rules were checked (see data/SOURCES.md):
#   official          – read in the official notice/guide itself
#   official-summary  – official source's text seen via a search summary/excerpt only
#   placeholder       – not checked; never shown as a real rule
VERIFICATION_LEVELS = ("official", "official-summary", "placeholder")

# Tunable quality gates for Rekognition DetectFaces output. These are engineering
# defaults, not exam rules; an exam can override any of them under "thresholds".
DEFAULT_THRESHOLDS: dict[str, float] = {
    "minFaceConfidence": 90.0,     # % — below this the "face" is ignored
    "eyesOpenMinConfidence": 80.0,  # % — warn if eyes reported closed this confidently
    "sunglassesMinConfidence": 80.0,
    "maxRoll": 12.0,               # degrees of head tilt
    "maxYaw": 20.0,                # degrees of head turn
    "maxPitch": 20.0,              # degrees of nodding
    "minSharpness": 20.0,          # Rekognition Quality.Sharpness, 0–100
    "minBrightness": 25.0,         # Rekognition Quality.Brightness, 0–100
    "maxBrightness": 92.0,
    "minFaceShare": 0.08,          # face box height / image height; smaller = too far away
}


_SAFE_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")  # without extension; ends up in a header


class SpecError(ValueError):
    """Raised when a spec is missing fields or has impossible values."""


@dataclass(frozen=True)
class DocSpec:
    width: int
    height: int
    min_kb: float
    max_kb: float
    format: str = "JPEG"
    background: tuple[int, int, int] = (255, 255, 255)
    dpi: int | None = None
    # Face framing (photo only): face box height as a share of output height, and
    # where the face centre sits vertically (0 = top, 0.5 = middle).
    face_height_ratio: float = 0.5
    face_center_y: float = 0.47
    # Minimum space kept above the detected face box, as a share of face height.
    # Rekognition's box stops near the hairline, so this protects the top of the head.
    min_headroom_ratio: float = 0.4
    # File name some portals insist on (e.g. UPSC: "photo"/"signature").
    file_name: str | None = None
    # Human-readable rules the tool cannot enforce (background colour, ink, how to sign).
    notes: tuple[str, ...] = ()

    @property
    def aspect(self) -> float:
        return self.width / self.height


@dataclass(frozen=True)
class ExamSpec:
    exam_id: str
    name: str
    verification: str
    photo: DocSpec | None
    signature: DocSpec | None
    thresholds: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))
    verify_at: str = ""
    category: str = "exam"
    source: str = ""
    checked_on: str = ""
    notes: tuple[str, ...] = ()
    short_name: str = ""

    @property
    def verified(self) -> bool:
        return self.verification == "official"

    @property
    def doc_types(self) -> tuple[str, ...]:
        return tuple(t for t in DOC_TYPES if getattr(self, t) is not None)

    def doc(self, doc_type: str) -> DocSpec:
        if doc_type not in DOC_TYPES:
            raise SpecError(f"docType must be one of {DOC_TYPES}, got {doc_type!r}")
        spec = getattr(self, doc_type)
        if spec is None:
            raise SpecError(f"{self.name} does not accept a {doc_type} upload")
        return spec


def to_plain(value: Any) -> Any:
    """Convert DynamoDB Decimals (recursively) into int/float."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: to_plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [to_plain(v) for v in value]
    return value


def doc_spec_from_dict(raw: dict[str, Any], doc_type: str = "photo") -> DocSpec:
    raw = to_plain(raw)
    try:
        spec = DocSpec(
            width=int(raw["width"]),
            height=int(raw["height"]),
            min_kb=float(raw["minKb"]),
            max_kb=float(raw["maxKb"]),
            format=str(raw.get("format", "JPEG")).upper(),
            background=tuple(int(c) for c in raw.get("background", (255, 255, 255))),
            dpi=int(raw["dpi"]) if raw.get("dpi") else None,
            face_height_ratio=float(raw.get("faceHeightRatio", 0.5)),
            face_center_y=float(raw.get("faceCenterY", 0.47)),
            min_headroom_ratio=float(raw.get("minHeadroomRatio", 0.4)),
            file_name=str(raw["fileName"]) if raw.get("fileName") else None,
            notes=tuple(str(n) for n in raw.get("notes", ())),
        )
    except KeyError as exc:
        raise SpecError(f"{doc_type} spec missing field {exc}") from exc

    if spec.width <= 0 or spec.height <= 0:
        raise SpecError(f"{doc_type}: width/height must be positive")
    if not 0 <= spec.min_kb < spec.max_kb:
        raise SpecError(f"{doc_type}: need 0 <= minKb < maxKb")
    if spec.format not in ("JPEG", "JPG"):
        raise SpecError(f"{doc_type}: only JPEG output is supported, got {spec.format}")
    if len(spec.background) != 3:
        raise SpecError(f"{doc_type}: background must be [r, g, b]")
    if not 0.1 <= spec.face_height_ratio <= 0.9:
        raise SpecError(f"{doc_type}: faceHeightRatio must be between 0.1 and 0.9")
    if not 0.2 <= spec.face_center_y <= 0.6:
        raise SpecError(f"{doc_type}: faceCenterY must be between 0.2 and 0.6")
    if spec.file_name is not None and not _SAFE_NAME.match(spec.file_name):
        raise SpecError(f"{doc_type}: fileName must be 1–40 letters, digits, '_' or '-'")
    return spec


def exam_spec_from_dict(raw: dict[str, Any]) -> ExamSpec:
    raw = to_plain(raw)
    for key in ("examId", "name"):
        if key not in raw:
            raise SpecError(f"spec missing {key!r}")
    if not any(raw.get(t) for t in DOC_TYPES):
        raise SpecError(f"{raw['examId']}: needs a photo and/or signature spec")
    # Older rows only have the boolean "verified".
    verification = raw.get("verification") or ("official" if raw.get("verified") else "placeholder")
    if verification not in VERIFICATION_LEVELS:
        raise SpecError(f"{raw['examId']}: verification must be one of {VERIFICATION_LEVELS}")
    category = raw.get("category", "exam")
    if category not in CATEGORIES:
        raise SpecError(f"{raw['examId']}: category must be one of {CATEGORIES}")
    thresholds = dict(DEFAULT_THRESHOLDS)
    thresholds.update({k: float(v) for k, v in raw.get("thresholds", {}).items()})
    return ExamSpec(
        exam_id=raw["examId"],
        name=raw["name"],
        verification=verification,
        photo=doc_spec_from_dict(raw["photo"], "photo") if raw.get("photo") else None,
        signature=doc_spec_from_dict(raw["signature"], "signature") if raw.get("signature") else None,
        thresholds=thresholds,
        verify_at=raw.get("verifyAt", ""),
        category=category,
        source=raw.get("source", ""),
        checked_on=raw.get("checkedOn", ""),
        notes=tuple(str(n) for n in raw.get("notes", ())),
        short_name=str(raw.get("shortName") or raw["name"]),
    )


def load_exam_specs(path: str | Path) -> dict[str, ExamSpec]:
    data = json.loads(Path(path).read_text())
    specs = {}
    for raw in data["exams"]:
        spec = exam_spec_from_dict(raw)
        if spec.exam_id in specs:
            raise SpecError(f"duplicate examId {spec.exam_id}")
        specs[spec.exam_id] = spec
    return specs
