from decimal import Decimal

import pytest

from imaging.specs import (CATEGORIES, VERIFICATION_LEVELS, SpecError, doc_spec_from_dict,
                           exam_spec_from_dict, to_plain)


def test_bundled_specs_are_sourced(exam_specs):
    assert {"SSC_CGL", "UPSC_CSE", "IBPS_PO", "PAN", "OCI", "US_VISA"} <= set(exam_specs)
    for spec in exam_specs.values():
        # Every rule must point at where it came from and when it was checked.
        assert spec.verification in VERIFICATION_LEVELS and spec.verification != "placeholder"
        assert spec.source and spec.checked_on and spec.verify_at
        assert spec.category in CATEGORIES and spec.doc_types
        assert 0 < len(spec.short_name) <= 16  # fits on a pill
        for t in spec.doc_types:
            doc = spec.doc(t)
            assert doc.min_kb < doc.max_kb and doc.width > 0 and doc.height > 0
    assert exam_specs["SSC_CGL"].doc_types == ("signature",)  # photo is taken live by SSC
    for gone in ("STATE_PSC_SAMPLE", "AADHAAR", "MPSC", "MPPSC"):  # removed by owner decision
        assert gone not in exam_specs


def test_legacy_verified_flag_and_optional_docs():
    doc = {"width": 10, "height": 10, "minKb": 0, "maxKb": 1}
    spec = exam_spec_from_dict({"examId": "X", "name": "X", "verified": True, "signature": doc})
    assert spec.verification == "official" and spec.verified and spec.doc_types == ("signature",)
    with pytest.raises(SpecError, match="does not accept a photo"):
        spec.doc("photo")
    assert exam_spec_from_dict({"examId": "Y", "name": "Y", "photo": doc}).verification == "placeholder"


@pytest.mark.parametrize("raw", [
    {"examId": "X", "name": "X"},                                    # no documents
    {"examId": "X", "name": "X", "category": "bank", "photo": {"width": 1, "height": 1, "minKb": 0, "maxKb": 1}},
    {"examId": "X", "name": "X", "verification": "probably", "photo": {"width": 1, "height": 1, "minKb": 0, "maxKb": 1}},
    {"examId": "X", "name": "X", "photo": {"width": 1, "height": 1, "minKb": 0, "maxKb": 1, "fileName": "../x"}},
])
def test_invalid_service_specs_rejected(raw):
    with pytest.raises(SpecError):
        exam_spec_from_dict(raw)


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
