"""Lambda handler tests with in-memory fakes for S3, DynamoDB and Rekognition."""
import io
import json
import os

os.environ.setdefault("AWS_DEFAULT_REGION", "ap-southeast-2")

import pytest  # noqa: E402
from botocore.exceptions import ClientError  # noqa: E402
from PIL import Image  # noqa: E402

from conftest import ROOT, face_detail, portrait, to_bytes  # noqa: E402

import app as processor  # noqa: E402
import exams  # noqa: E402
import status  # noqa: E402
import upload_url  # noqa: E402


class FakeTable:
    def __init__(self, key, items=()):
        self.key, self.items = key, {it[key]: dict(it) for it in items}

    def get_item(self, Key, **_):
        item = self.items.get(Key[self.key])
        return {"Item": dict(item)} if item else {}

    def put_item(self, Item):
        self.items[Item[self.key]] = dict(Item)

    def scan(self, **_):
        return {"Items": list(self.items.values())}

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues,
                    ExpressionAttributeNames=None, ConditionExpression=None, **_):
        names = ExpressionAttributeNames or {}
        item = self.items.get(Key[self.key])
        if ConditionExpression:
            field, value = (s.strip() for s in ConditionExpression.split("="))
            if not item or item.get(names.get(field, field)) != ExpressionAttributeValues[value]:
                raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}},
                                  "UpdateItem")
        for assignment in UpdateExpression.removeprefix("SET ").split(", "):
            field, value = (s.strip() for s in assignment.split("="))
            item[names.get(field, field)] = ExpressionAttributeValues[value]
        return {"Attributes": dict(item)}


class FakeS3:
    def __init__(self):
        self.objects, self.deleted = {}, []

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.objects[(Bucket, Key)])}

    def put_object(self, Bucket, Key, Body, **_):
        self.objects[(Bucket, Key)] = Body

    def delete_object(self, Bucket, Key):
        self.deleted.append(Key)
        self.objects.pop((Bucket, Key), None)

    def generate_presigned_post(self, Bucket, Key, Fields, Conditions, ExpiresIn):
        return {"url": f"https://{Bucket}.s3.amazonaws.com/", "fields": {"key": Key, **Fields}}

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f"https://signed/{Params['Key']}"


class FakeRekognition:
    def __init__(self, faces):
        self.faces, self.calls = faces, 0

    def detect_faces(self, Image, Attributes):
        self.calls += 1
        return {"FaceDetails": self.faces}


@pytest.fixture
def aws(monkeypatch):
    specs = json.loads((ROOT / "data" / "exam_specs.json").read_text())["exams"]
    specs_table, jobs_table, s3 = FakeTable("examId", specs), FakeTable("jobId"), FakeS3()
    for module in (upload_url, status, exams, processor):
        for name, fake in (("specs_table", specs_table), ("jobs_table", jobs_table), ("s3", s3)):
            if hasattr(module, name):
                monkeypatch.setattr(module, name, fake)
    monkeypatch.setattr(processor, "rekognition", FakeRekognition([face_detail()]))
    monkeypatch.setattr(processor, "OUTPUT_BUCKET", "out")
    return jobs_table, s3


def create_job(**body):
    payload = {"examId": "IBPS_PO", "docType": "photo", "contentType": "image/jpeg", **body}
    return upload_url.handler({"body": json.dumps(payload)}, None)


def s3_event(job_id, size=1000):
    return {"Records": [{"s3": {"bucket": {"name": "in"},
                                "object": {"key": f"uploads/{job_id}/original", "size": size}}}]}


def run_processor(aws, image_bytes, **job_body):
    jobs, s3 = aws
    job_id = json.loads(create_job(**job_body)["body"])["jobId"]
    s3.objects[("in", f"uploads/{job_id}/original")] = image_bytes
    processor.handler(s3_event(job_id), None)
    return job_id, jobs.items[job_id]


# ------------------------------------------------------------ upload-url

def test_upload_url_creates_job(aws):
    jobs, _ = aws
    res = create_job()
    body = json.loads(res["body"])
    assert res["statusCode"] == 201
    assert body["upload"]["fields"]["key"] == f"uploads/{body['jobId']}/original"
    job = jobs.items[body["jobId"]]
    assert job["status"] == "AWAITING_UPLOAD" and job["ttl"] > job["createdAt"]


@pytest.mark.parametrize("body,code", [
    ({"examId": "NOPE"}, 404),
    ({"docType": "aadhaar"}, 400),
    ({"contentType": "application/pdf"}, 400),
    ({"crop": {"x": 0, "y": 0, "width": -5, "height": 10}}, 400),
    ({"crop": {"x": "1", "y": 0, "width": 5, "height": 10}}, 400),
])
def test_upload_url_validation(aws, body, code):
    assert create_job(**body)["statusCode"] == code


def test_upload_url_rejects_doc_type_service_does_not_accept(aws):
    # SSC takes a live photo in its own form, so only a signature can be prepared.
    res = create_job(examId="SSC_CGL", docType="photo")
    assert res["statusCode"] == 400 and "does not accept a photo" in json.loads(res["body"])["error"]
    assert create_job(examId="SSC_CGL", docType="signature")["statusCode"] == 201


def test_upload_url_rejects_bad_json(aws):
    assert upload_url.handler({"body": "{oops"}, None)["statusCode"] == 400


# ------------------------------------------------------------ processor

def test_photo_job_end_to_end(aws):
    img, _ = portrait()
    job_id, job = run_processor(aws, to_bytes(img))
    _, s3 = aws
    assert job["status"] == "DONE", job.get("error")
    out = Image.open(io.BytesIO(s3.objects[("out", job["result"]["outputKey"])]))
    assert out.size == (200, 230)
    # IBPS rules were read in the official notice: no "unverified" warning.
    assert not any("placeholder" in w or "summary" in w for w in job["warnings"])
    assert f"uploads/{job_id}/original" in s3.deleted  # original removed for privacy

    st = json.loads(status.handler({"pathParameters": {"jobId": job_id}}, None)["body"])
    assert st["status"] == "DONE" and st["result"]["downloadUrl"].startswith("https://")
    assert "outputKey" not in st["result"]


def test_no_face_fails_job(aws, monkeypatch):
    monkeypatch.setattr(processor, "rekognition", FakeRekognition([]))
    img, _ = portrait()
    _, job = run_processor(aws, to_bytes(img))
    assert job["status"] == "FAILED" and "No face" in job["error"]


def test_manual_crop_allows_no_face_with_warning(aws, monkeypatch):
    monkeypatch.setattr(processor, "rekognition", FakeRekognition([]))
    img, _ = portrait()
    _, job = run_processor(aws, to_bytes(img),
                           crop={"x": 100, "y": 100, "width": 200, "height": 230})
    assert job["status"] == "DONE"
    assert any("No face" in w for w in job["warnings"])


def test_signature_job_skips_rekognition(aws, signature_image, monkeypatch):
    rek = FakeRekognition([])
    monkeypatch.setattr(processor, "rekognition", rek)
    _, job = run_processor(aws, to_bytes(signature_image), docType="signature")
    assert job["status"] == "DONE" and rek.calls == 0
    assert (job["result"]["widthPx"], job["result"]["heightPx"]) == (140, 60)


def test_required_file_name_is_used_for_download(aws):
    img, _ = portrait()
    job_id, job = run_processor(aws, to_bytes(img), examId="UPSC_CSE")
    assert job["status"] == "DONE", job.get("error")
    assert job["result"]["outputKey"] == f"results/{job_id}/photo.jpg"
    st = json.loads(status.handler({"pathParameters": {"jobId": job_id}}, None)["body"])
    assert st["result"]["downloadUrl"].endswith("/photo.jpg")


def test_official_summary_rules_get_a_double_check_warning(aws):
    img, _ = portrait()
    _, job = run_processor(aws, to_bytes(img), examId="OCI")
    assert job["status"] == "DONE", job.get("error")
    assert (job["result"]["widthPx"], job["result"]["heightPx"]) == (600, 600)
    assert any("summary of the official source" in w for w in job["warnings"])


def test_upsc_triple_signature_fits_350_to_500_px(aws, signature_image):
    _, job = run_processor(aws, to_bytes(signature_image), examId="UPSC_CSE", docType="signature")
    r = job["result"]
    assert job["status"] == "DONE", job.get("error")
    assert 350 <= r["widthPx"] <= 500 and 350 <= r["heightPx"] <= 500
    assert 20 * 1024 <= r["sizeBytes"] <= 100 * 1000


def test_duplicate_event_is_ignored(aws):
    jobs, s3 = aws
    img, _ = portrait()
    job_id, job = run_processor(aws, to_bytes(img))
    finished = job["finishedAt"]
    processor.handler(s3_event(job_id), None)  # S3 redelivers
    assert jobs.items[job_id]["finishedAt"] == finished


def test_corrupt_upload_fails_cleanly(aws):
    _, job = run_processor(aws, b"garbage")
    assert job["status"] == "FAILED" and "Could not read" in job["error"]


# ------------------------------------------------------------ status / exams

def test_status_validation(aws):
    assert status.handler({"pathParameters": {"jobId": "../etc"}}, None)["statusCode"] == 400
    assert status.handler({"pathParameters": {"jobId": "a" * 32}}, None)["statusCode"] == 404


def test_exams_lists_public_fields(aws):
    body = json.loads(exams.handler({}, None)["body"])
    ids = {e["examId"] for e in body["exams"]}
    assert {"SSC_CGL", "PAN", "OCI"} <= ids
    by_id = {e["examId"]: e for e in body["exams"]}
    assert by_id["SSC_CGL"]["photo"] is None and by_id["SSC_CGL"]["signature"]["width"] > 0
    assert by_id["PAN"]["shortName"] == "PAN card"
    assert by_id["PAN"]["category"] == "id" and by_id["OCI"]["category"] == "passport_visa"
    assert by_id["UPSC_CSE"]["photo"]["fileName"] == "photo"
    assert by_id["OCI"]["verification"] == "official-summary" and not by_id["OCI"]["verified"]
    for e in body["exams"]:
        for doc in (e["photo"], e["signature"]):
            assert doc is None or "faceHeightRatio" not in doc
    cats = [e["category"] for e in body["exams"]]
    assert cats == sorted(cats)
