"""Exam specification model.

Specs live in DynamoDB (ExamSpecs table) in production and in data/exam_specs.json
locally. Both use the same camelCase JSON shape, parsed here into DocSpec.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

DOC_TYPES = ("photo", "signature")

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

    @property
    def aspect(self) -> float:
        return self.width / self.height


@dataclass(frozen=True)
class ExamSpec:
    exam_id: str
    name: str
    verified: bool
    photo: DocSpec
    signature: DocSpec
    thresholds: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_THRESHOLDS))
    verify_at: str = ""

    def doc(self, doc_type: str) -> DocSpec:
        if doc_type not in DOC_TYPES:
            raise SpecError(f"docType must be one of {DOC_TYPES}, got {doc_type!r}")
        return self.photo if doc_type == "photo" else self.signature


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
    return spec


def exam_spec_from_dict(raw: dict[str, Any]) -> ExamSpec:
    raw = to_plain(raw)
    for key in ("examId", "name", "photo", "signature"):
        if key not in raw:
            raise SpecError(f"exam spec missing {key!r}")
    thresholds = dict(DEFAULT_THRESHOLDS)
    thresholds.update({k: float(v) for k, v in raw.get("thresholds", {}).items()})
    return ExamSpec(
        exam_id=raw["examId"],
        name=raw["name"],
        verified=bool(raw.get("verified", False)),
        photo=doc_spec_from_dict(raw["photo"], "photo"),
        signature=doc_spec_from_dict(raw["signature"], "signature"),
        thresholds=thresholds,
        verify_at=raw.get("verifyAt", ""),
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
