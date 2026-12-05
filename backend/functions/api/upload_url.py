"""POST /upload-url — create a job and return a pre-signed S3 POST for the upload.

A pre-signed POST (not PUT) lets S3 itself enforce the content type and a maximum
file size, so oversized uploads never reach the processor.
"""
from __future__ import annotations

import json
import os
import time
import uuid

import boto3

from common import (ALLOWED_CONTENT_TYPES, DOC_TYPES, JOB_TTL_SECONDS, MAX_UPLOAD_BYTES,
                    error, logger, regional_s3_client, response)

s3 = regional_s3_client()
dynamodb = boto3.resource("dynamodb")
jobs_table = dynamodb.Table(os.environ.get("JOBS_TABLE", "Jobs"))
specs_table = dynamodb.Table(os.environ.get("EXAM_SPECS_TABLE", "ExamSpecs"))
INPUT_BUCKET = os.environ.get("INPUT_BUCKET", "")
URL_EXPIRY = 300


def _parse_crop(raw):
    """Optional manual crop {x, y, width, height} in source-image pixels."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("crop must be an object")
    crop = {}
    for key in ("x", "y", "width", "height"):
        value = raw.get(key)
        if not isinstance(value, (int, float)) or value != value or abs(value) > 20000:
            raise ValueError(f"crop.{key} must be a number")
        crop[key] = int(round(value))
    if crop["width"] <= 0 or crop["height"] <= 0:
        raise ValueError("crop width/height must be positive")
    return crop


def handler(event, context):
    try:
        body = json.loads(event.get("body") or "{}")
    except json.JSONDecodeError:
        return error(400, "Body must be JSON")

    exam_id = body.get("examId")
    doc_type = body.get("docType")
    content_type = body.get("contentType", "image/jpeg")
    if not isinstance(exam_id, str) or not exam_id:
        return error(400, "examId is required")
    if doc_type not in DOC_TYPES:
        return error(400, f"docType must be one of {list(DOC_TYPES)}")
    if content_type not in ALLOWED_CONTENT_TYPES:
        return error(400, "Only JPEG or PNG images are accepted")
    try:
        crop = _parse_crop(body.get("crop"))
    except ValueError as exc:
        return error(400, str(exc))

    spec = specs_table.get_item(Key={"examId": exam_id},
                                ProjectionExpression="examId, #n, photo, signature",
                                ExpressionAttributeNames={"#n": "name"}).get("Item")
    if not spec:
        return error(404, f"Unknown exam {exam_id}")
    if not spec.get(doc_type):
        return error(400, f"{spec.get('name', exam_id)} does not accept a {doc_type} upload")

    job_id = uuid.uuid4().hex
    key = f"uploads/{job_id}/original"
    now = int(time.time())
    item = {
        "jobId": job_id, "status": "AWAITING_UPLOAD", "examId": exam_id,
        "docType": doc_type, "inputKey": key, "createdAt": now,
        "ttl": now + JOB_TTL_SECONDS,
    }
    if crop:
        item["crop"] = crop
    jobs_table.put_item(Item=item)

    post = s3.generate_presigned_post(
        Bucket=INPUT_BUCKET,
        Key=key,
        Fields={"Content-Type": content_type},
        Conditions=[
            {"Content-Type": content_type},
            ["content-length-range", 1, MAX_UPLOAD_BYTES],
        ],
        ExpiresIn=URL_EXPIRY,
    )
    logger.info(json.dumps({"event": "job_created", "jobId": job_id, "examId": exam_id,
                            "docType": doc_type, "manualCrop": bool(crop)}))
    return response(201, {"jobId": job_id, "upload": post, "maxBytes": MAX_UPLOAD_BYTES})
