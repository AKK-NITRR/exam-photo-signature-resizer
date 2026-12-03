#!/usr/bin/env python3
"""Validate data/exam_specs.json and write it to the ExamSpecs DynamoDB table.

  python scripts/seed_exam_specs.py --dry-run                 # validate only, no AWS
  python scripts/seed_exam_specs.py --stack exam-resizer      # look up table from stack
  python scripts/seed_exam_specs.py --table exam-resizer-ExamSpecs
"""
from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from imaging.specs import exam_spec_from_dict  # noqa: E402


def table_from_stack(stack: str, region: str | None) -> str:
    import boto3
    cfn = boto3.client("cloudformation", region_name=region)
    outputs = cfn.describe_stacks(StackName=stack)["Stacks"][0]["Outputs"]
    return next(o["OutputValue"] for o in outputs if o["OutputKey"] == "ExamSpecsTableName")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--file", type=Path, default=ROOT / "data" / "exam_specs.json")
    p.add_argument("--table")
    p.add_argument("--stack", default="exam-resizer")
    p.add_argument("--region")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    # parse_float=Decimal: DynamoDB stores numbers as Decimal, never float.
    exams = json.loads(args.file.read_text(), parse_float=Decimal)["exams"]
    for raw in exams:
        exam_spec_from_dict(raw)  # raises SpecError on bad data
    unverified = [e["examId"] for e in exams if not e.get("verified")]
    print(f"{len(exams)} exam specs valid.")
    if unverified:
        print("UNVERIFIED placeholders (check official notifications):", ", ".join(unverified))
    if args.dry_run:
        return 0

    import boto3
    table_name = args.table or table_from_stack(args.stack, args.region)
    table = boto3.resource("dynamodb", region_name=args.region).Table(table_name)
    with table.batch_writer(overwrite_by_pkeys=["examId"]) as batch:
        for raw in exams:
            batch.put_item(Item=raw)
    print(f"Wrote {len(exams)} items to {table_name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
