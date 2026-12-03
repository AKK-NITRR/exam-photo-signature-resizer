from decimal import Decimal

import pytest

from imaging.specs import SpecError, doc_spec_from_dict, exam_spec_from_dict, to_plain


def test_bundled_specs_load_and_are_marked_unverified(exam_specs):
    assert {"SSC_CGL", "UPSC_CSE", "IBPS_PO"} <= set(exam_specs)
    for spec in exam_specs.values():
        # Placeholders must stay flagged until the owner checks official notifications.
        assert spec.verified is False
        assert spec.verify_at
        for doc in (spec.photo, spec.signature):
            assert doc.min_kb < doc.max_kb and doc.width > 0 and doc.height > 0


def test_dynamodb_decimals_are_converted():
    raw = {"width": Decimal("200"), "height": Decimal("230"),
           "minKb": Decimal("20"), "maxKb": Decimal("50.5")}
    spec = doc_spec_from_dict(raw)
    assert spec.width == 200 and spec.max_kb == 50.5
    assert to_plain({"a": [Decimal("1.5")]}) == {"a": [1.5]}


@pytest.mark.parametrize("bad", [
    {"width": 200, "height": 230, "minKb": 50, "maxKb": 20},
    {"width": 0, "height": 230, "minKb": 1, "maxKb": 20},
    {"width": 200, "height": 230, "minKb": 1, "maxKb": 20, "format": "PNG"},
    {"width": 200, "minKb": 1, "maxKb": 20},
])
def test_invalid_doc_specs_rejected(bad):
    with pytest.raises(SpecError):
        doc_spec_from_dict(bad)


def test_exam_threshold_overrides_merge_with_defaults():
    doc = {"width": 1, "height": 1, "minKb": 0, "maxKb": 1}
    spec = exam_spec_from_dict({"examId": "X", "name": "X", "photo": doc, "signature": doc,
                                "thresholds": {"maxRoll": Decimal("30")}})
    assert spec.thresholds["maxRoll"] == 30 and "maxYaw" in spec.thresholds
    with pytest.raises(SpecError):
        spec.doc("aadhaar")
