"""Every bundled service must be achievable: exact pixels and a size inside its KB window."""
import pytest

from conftest import portrait
from imaging.core import kb_window, process_photo, process_signature
from imaging.specs import load_exam_specs

from conftest import ROOT

SPECS = load_exam_specs(ROOT / "data" / "exam_specs.json")
CASES = [(sid, t) for sid, s in SPECS.items() for t in s.doc_types]


@pytest.mark.parametrize("service,doc_type", CASES, ids=[f"{s}-{t}" for s, t in CASES])
def test_service_output_meets_its_rules(service, doc_type, signature_image):
    doc = SPECS[service].doc(doc_type)
    if doc_type == "photo":
        img, face = portrait(size=(900, 1200))
        result = process_photo(img, doc, face_box=face)
    else:
        result = process_signature(signature_image, doc)
    lo, hi = kb_window(doc.min_kb, doc.max_kb)
    assert (result.width, result.height) == (doc.width, doc.height)
    assert lo <= result.size_bytes <= hi, f"{result.size_kb} KB not in {doc.min_kb}–{doc.max_kb}"
