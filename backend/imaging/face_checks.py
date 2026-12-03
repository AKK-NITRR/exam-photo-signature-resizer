"""Turn Rekognition DetectFaces output into a crop box plus errors/warnings.

Pure function over the API response so it can be unit-tested without AWS.
Errors stop automatic processing; warnings are shown to the student.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .specs import DEFAULT_THRESHOLDS


@dataclass
class FaceCheckResult:
    # Normalised (0–1) bounding box of the chosen face: left, top, width, height.
    face_box: tuple[float, float, float, float] | None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and self.face_box is not None


def _attr(face: dict[str, Any], name: str) -> tuple[bool | None, float]:
    item = face.get(name) or {}
    return item.get("Value"), float(item.get("Confidence", 0.0))


def evaluate_faces(face_details: list[dict[str, Any]],
                   thresholds: dict[str, float] | None = None) -> FaceCheckResult:
    t = dict(DEFAULT_THRESHOLDS)
    t.update(thresholds or {})

    faces = [f for f in face_details if float(f.get("Confidence", 0)) >= t["minFaceConfidence"]]
    if not faces:
        return FaceCheckResult(None, errors=[
            "No face detected. Use a clear, front-facing photo with your full face visible."])
    if len(faces) > 1:
        return FaceCheckResult(None, errors=[
            f"{len(faces)} faces detected. The photo must show only you."])

    face = faces[0]
    bb = face["BoundingBox"]
    box = (float(bb["Left"]), float(bb["Top"]), float(bb["Width"]), float(bb["Height"]))
    result = FaceCheckResult(box)
    warn = result.warnings.append

    eyes_open, eyes_conf = _attr(face, "EyesOpen")
    if eyes_open is False and eyes_conf >= t["eyesOpenMinConfidence"]:
        warn("Your eyes look closed. Retake the photo with eyes open.")

    sunglasses, sun_conf = _attr(face, "Sunglasses")
    if sunglasses is True and sun_conf >= t["sunglassesMinConfidence"]:
        result.errors.append("Sunglasses detected. Remove them and retake the photo.")

    pose = face.get("Pose") or {}
    if abs(float(pose.get("Roll", 0))) > t["maxRoll"]:
        warn("Your head is tilted. Keep your head straight.")
    if abs(float(pose.get("Yaw", 0))) > t["maxYaw"]:
        warn("Your face is turned sideways. Look straight at the camera.")
    if abs(float(pose.get("Pitch", 0))) > t["maxPitch"]:
        warn("Your head is tilted up or down. Look straight at the camera.")

    quality = face.get("Quality") or {}
    if "Sharpness" in quality and float(quality["Sharpness"]) < t["minSharpness"]:
        warn("The photo looks blurry. Use a sharper photo.")
    if "Brightness" in quality:
        brightness = float(quality["Brightness"])
        if brightness < t["minBrightness"]:
            warn("The photo is too dark. Use better lighting.")
        elif brightness > t["maxBrightness"]:
            warn("The photo is overexposed (too bright).")

    if box[3] < t["minFaceShare"]:
        warn("Your face is very small in the photo. Take it closer for better quality.")

    return result
