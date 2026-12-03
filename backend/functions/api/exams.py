"""GET /exams — list exams and their rules for the frontend dropdown."""
from __future__ import annotations

import os

import boto3

from common import response

specs_table = boto3.resource("dynamodb").Table(os.environ.get("EXAM_SPECS_TABLE", "ExamSpecs"))
PUBLIC_FIELDS = ("width", "height", "minKb", "maxKb", "format")


def handler(event, context):
    items, kwargs = [], {}
    while True:  # a handful of rows, but paginate correctly anyway
        page = specs_table.scan(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    exams = [{
        "examId": it["examId"],
        "name": it["name"],
        "verified": bool(it.get("verified", False)),
        "verifyAt": it.get("verifyAt", ""),
        "photo": {k: it["photo"][k] for k in PUBLIC_FIELDS if k in it["photo"]},
        "signature": {k: it["signature"][k] for k in PUBLIC_FIELDS if k in it["signature"]},
    } for it in items]
    exams.sort(key=lambda e: e["name"])
    return {**response(200, {"exams": exams}),
            "headers": {"Content-Type": "application/json", "Cache-Control": "max-age=300"}}
