#!/usr/bin/env python3
"""Validate data/exam_specs.json and write it to the ExamSpecs DynamoDB table.

  python scripts/seed_exam_specs.py --dry-run                 # validate only, no AWS
  python scripts/seed_exam_specs.py --stack exam-resizer      # look up table from stack
  python scripts/seed_exam_specs.py --table exam-resizer-ExamSpecs
  python scripts/seed_exam_specs.py --prune                    # also delete rows not in the file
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
    p.add_argument("--prune", action="store_true",
                   help="delete table rows whose examId is not in the file")
    args = p.parse_args()

    # parse_float=Decimal: DynamoDB stores numbers as Decimal, never float.
    exams = json.loads(args.file.read_text(), parse_float=Decimal)["exams"]
    specs = [exam_spec_from_dict(raw) for raw in exams]  # raises SpecError on bad data
    ids = [s.exam_id for s in specs]
    if len(set(ids)) != len(ids):
        raise SystemExit("duplicate examId in file")
    print(f"{len(specs)} specs valid.")
    for level in ("official-summary", "placeholder"):
        hit = [s.exam_id for s in specs if s.verification == level]
        if hit:
            print(f"  {level}: {', '.join(hit)}")
    if args.dry_run:
        return 0

    import boto3
    table_name = args.table or table_from_stack(args.stack, args.region)
    table = boto3.resource("dynamodb", region_name=args.region).Table(table_name)
    with table.batch_writer(overwrite_by_pkeys=["examId"]) as batch:
        for raw in exams:
            batch.put_item(Item=raw)
    print(f"Wrote {len(exams)} items to {table_name}.")
    if args.prune:
        existing = [it["examId"] for it in table.scan(ProjectionExpression="examId")["Items"]]
        stale = sorted(set(existing) - set(ids))
        for exam_id in stale:
            table.delete_item(Key={"examId": exam_id})
        print(f"Pruned {len(stale)} stale rows: {', '.join(stale) or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
