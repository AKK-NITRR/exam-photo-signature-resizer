"""Exam photo & signature image processing (pure Python + Pillow, no AWS)."""
from .core import (ProcessingError, ProcessResult, load_image, process_photo,
                   process_signature, to_detection_jpeg)
from .face_checks import FaceCheckResult, evaluate_faces
from .specs import DocSpec, ExamSpec, SpecError, exam_spec_from_dict, load_exam_specs

__all__ = [
    "DocSpec", "ExamSpec", "FaceCheckResult", "ProcessResult", "ProcessingError",
    "SpecError", "evaluate_faces", "exam_spec_from_dict", "load_exam_specs",
    "load_image", "process_photo", "process_signature", "to_detection_jpeg",
]
