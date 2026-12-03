"""GET /status/{jobId} — job state, warnings and (when done) a short-lived download URL."""
from __future__ import annotations

import os
import re

import boto3

from common import error, regional_s3_client, response

s3 = regional_s3_client()
jobs_table = boto3.resource("dynamodb").Table(os.environ.get("JOBS_TABLE", "Jobs"))
OUTPUT_BUCKET = os.environ.get("OUTPUT_BUCKET", "")
JOB_ID = re.compile(r"^[0-9a-f]{32}$")
URL_EXPIRY = 900


def handler(event, context):
    job_id = (event.get("pathParameters") or {}).get("jobId", "")
    if not JOB_ID.match(job_id):
        return error(400, "Invalid jobId")

    job = jobs_table.get_item(Key={"jobId": job_id}).get("Item")
    if not job:
        return error(404, "Job not found (files are deleted after 24 hours)")

    body = {
        "jobId": job_id,
        "status": job["status"],
        "examId": job.get("examId"),
        "docType": job.get("docType"),
        "warnings": job.get("warnings", []),
        "error": job.get("error"),
    }
    if job["status"] == "DONE" and job.get("result"):
        result = dict(job["result"])
        key = result.pop("outputKey")
        params = {"Bucket": OUTPUT_BUCKET, "Key": key}
        result["previewUrl"] = s3.generate_presigned_url(
            "get_object", Params=params, ExpiresIn=URL_EXPIRY)
        result["downloadUrl"] = s3.generate_presigned_url(
            "get_object",
            Params={**params, "ResponseContentDisposition":
                    f'attachment; filename="{key.rsplit("/", 1)[-1]}"'},
            ExpiresIn=URL_EXPIRY)
        body["result"] = result
    return response(200, body)
