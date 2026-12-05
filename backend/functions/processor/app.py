"""Lambda 2 — S3 ObjectCreated on uploads/{jobId}/original → compliant JPEG.

Pipeline: EXIF fix → Rekognition DetectFaces checks (photos) → face-aware or manual
crop → exact resize → JPEG quality search into the KB window → output bucket → job DONE.
"""
from __future__ import annotations

import json
import logging
import os
import time
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError

from imaging import (ProcessingError, evaluate_faces, exam_spec_from_dict, load_image,
                     process_photo, process_signature, to_detection_jpeg)

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

s3 = boto3.client("s3")
rekognition = boto3.client("rekognition")
dynamodb = boto3.resource("dynamodb")
jobs_table = dynamodb.Table(os.environ.get("JOBS_TABLE", "Jobs"))
specs_table = dynamodb.Table(os.environ.get("EXAM_SPECS_TABLE", "ExamSpecs"))
OUTPUT_BUCKET = os.environ.get("OUTPUT_BUCKET", "")
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", 10 * 1024 * 1024))


def log(event: str, **fields) -> None:
    logger.info(json.dumps({"event": event, **fields}))


def claim_job(job_id: str) -> dict | None:
    """Move AWAITING_UPLOAD → PROCESSING atomically; None if already handled.

    S3 delivers events at least once, so a duplicate event must not reprocess.
    """
    try:
        return jobs_table.update_item(
            Key={"jobId": job_id},
            UpdateExpression="SET #s = :processing, startedAt = :now",
            ConditionExpression="#s = :awaiting",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":processing": "PROCESSING", ":awaiting": "AWAITING_UPLOAD",
                                       ":now": int(time.time())},
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return None
        raise


def finish_job(job_id: str, status: str, **fields) -> None:
    names = {"#s": "status"}
    values = {":s": status, ":now": int(time.time())}
    sets = ["#s = :s", "finishedAt = :now"]
    for i, (name, value) in enumerate(fields.items()):
        names[f"#f{i}"] = name
        values[f":v{i}"] = value
        sets.append(f"#f{i} = :v{i}")
    jobs_table.update_item(Key={"jobId": job_id}, UpdateExpression="SET " + ", ".join(sets),
                           ExpressionAttributeNames=names, ExpressionAttributeValues=values)


def process_job(job: dict, data: bytes) -> dict:
    """Run the pipeline for one job; returns fields to store on the job."""
    raw_spec = specs_table.get_item(Key={"examId": job["examId"]}).get("Item")
    if not raw_spec:
        raise ProcessingError(f"Exam {job['examId']} is no longer available.")
    exam = exam_spec_from_dict(raw_spec)
    doc = exam.doc(job["docType"])
    crop = job.get("crop")
    img = load_image(data, doc.background)

    if job["docType"] == "signature":
        result = process_signature(img, doc, manual_crop=crop)
        face_warnings = []
    else:
        faces = rekognition.detect_faces(Image={"Bytes": to_detection_jpeg(img)},
                                         Attributes=["ALL"])["FaceDetails"]
        check = evaluate_faces(faces, exam.thresholds)
        log("face_check", jobId=job["jobId"], faces=len(faces),
            errors=check.errors, warnings=check.warnings)
        if check.errors and not crop:
            raise ProcessingError(" ".join(check.errors))
        # With a manual crop the student has framed it themselves: report, don't block.
        face_warnings = check.errors + check.warnings
        result = process_photo(img, doc, face_box=check.face_box, manual_crop=crop)

    name = doc.file_name or f"{exam.exam_id}_{job['docType']}"
    out_key = f"results/{job['jobId']}/{name}.jpg"
    s3.put_object(Bucket=OUTPUT_BUCKET, Key=out_key, Body=result.data,
                  ContentType="image/jpeg", ServerSideEncryption="AES256")
    warnings = face_warnings + result.warnings
    if exam.verification == "placeholder":
        warnings.append("These rules are unverified placeholders. Check the official "
                        "notification before uploading.")
    elif exam.verification == "official-summary":
        warnings.append("These rules come from a summary of the official source, not the "
                        "document itself. Double-check them on the official site.")
    return {
        "warnings": warnings,
        "result": {"outputKey": out_key, "widthPx": result.width, "heightPx": result.height,
                   "sizeBytes": result.size_bytes,
                   "sizeKb": str(result.size_kb),  # str: DynamoDB rejects floats
                   "quality": result.quality,
                   "minKb": str(doc.min_kb), "maxKb": str(doc.max_kb)},
    }


def handle_record(record: dict) -> None:
    bucket = record["s3"]["bucket"]["name"]
    key = unquote_plus(record["s3"]["object"]["key"])
    parts = key.split("/")
    if len(parts) != 3 or parts[0] != "uploads":
        log("skip_unexpected_key", key=key)
        return
    job_id = parts[1]

    job = claim_job(job_id)
    if job is None:
        log("skip_duplicate_or_unknown", jobId=job_id)
        return

    started = time.time()
    try:
        size = int(record["s3"]["object"].get("size", 0))
        if size > MAX_UPLOAD_BYTES:
            raise ProcessingError("File is too large.")
        data = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
        fields = process_job(job, data)
        finish_job(job_id, "DONE", **fields)
        log("job_done", jobId=job_id, ms=round((time.time() - started) * 1000),
            sizeBytes=fields["result"]["sizeBytes"], warnings=len(fields["warnings"]))
    except ProcessingError as exc:
        finish_job(job_id, "FAILED", error=str(exc))
        log("job_failed", jobId=job_id, reason=str(exc))
    except Exception:
        logger.exception("Unexpected error for job %s", job_id)
        finish_job(job_id, "FAILED", error="Something went wrong while processing. Please retry.")
    finally:
        # Privacy: the original is only needed for this one run.
        try:
            s3.delete_object(Bucket=bucket, Key=key)
        except ClientError:
            logger.warning("Could not delete %s (lifecycle rule will remove it)", key)


def handler(event, context):
    for record in event.get("Records", []):
        handle_record(record)
