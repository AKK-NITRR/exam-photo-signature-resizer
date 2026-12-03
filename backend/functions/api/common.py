"""Helpers shared by the small API Lambdas."""
from __future__ import annotations

import json
import logging
import os
from decimal import Decimal
from typing import Any

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

DOC_TYPES = ("photo", "signature")
ALLOWED_CONTENT_TYPES = ("image/jpeg", "image/png")
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", 10 * 1024 * 1024))
JOB_TTL_SECONDS = 24 * 3600  # matches the 1-day S3 lifecycle rule


def regional_s3_client():
    """S3 client whose pre-signed URLs use the regional endpoint.

    The default global endpoint answers 307 for buckets younger than a day or so, and
    browsers won't follow a redirect on a cross-origin POST, so uploads would fail.
    """
    import boto3
    from botocore.config import Config

    region = os.environ.get("AWS_REGION", "us-east-1")
    return boto3.client(
        "s3",
        region_name=region,
        endpoint_url=f"https://s3.{region}.amazonaws.com",
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
    )


def _default(o: Any) -> Any:
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    raise TypeError(type(o))


def response(status: int, body: Any) -> dict:
    # CORS headers are added by the HTTP API's CorsConfiguration.
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body, default=_default),
    }


def error(status: int, message: str) -> dict:
    return response(status, {"error": message})
