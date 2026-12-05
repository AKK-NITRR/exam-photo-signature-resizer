"""GET /exams — list services (exams, passport/visa, ID cards) and their rules."""
from __future__ import annotations

import os

import boto3

from common import response

specs_table = boto3.resource("dynamodb").Table(os.environ.get("EXAM_SPECS_TABLE", "ExamSpecs"))
PUBLIC_FIELDS = ("width", "height", "minKb", "maxKb", "format", "dpi", "fileName", "notes")


def _doc(raw):
    return {k: raw[k] for k in PUBLIC_FIELDS if k in raw} if raw else None


def _verification(it):
    return it.get("verification") or ("official" if it.get("verified") else "placeholder")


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
        "shortName": it.get("shortName") or it["name"],
        "category": it.get("category", "exam"),
        "verification": _verification(it),
        "verified": _verification(it) == "official",  # kept for older frontends
        "verifyAt": it.get("verifyAt", ""),
        "source": it.get("source", ""),
        "checkedOn": it.get("checkedOn", ""),
        "notes": it.get("notes", []),
        "photo": _doc(it.get("photo")),
        "signature": _doc(it.get("signature")),
    } for it in items]
    exams.sort(key=lambda e: (e["category"], e["name"]))
    return {**response(200, {"exams": exams}),
            "headers": {"Content-Type": "application/json", "Cache-Control": "max-age=300"}}
