#!/usr/bin/env python3
"""Run the image pipeline on a local file — no AWS needed by default.

  python scripts/process_local.py photo.jpg --exam SSC_CGL --type photo
  python scripts/process_local.py sign.jpg  --exam IBPS_PO --type signature
  python scripts/process_local.py photo.jpg --exam SSC_CGL --face 0.35,0.2,0.3,0.32
  python scripts/process_local.py photo.jpg --exam SSC_CGL --rekognition   # calls AWS (billable)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from imaging import (ProcessingError, evaluate_faces, load_exam_specs, load_image,  # noqa: E402
                     process_photo, process_signature, to_detection_jpeg)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("input", type=Path)
    p.add_argument("--exam", required=True)
    p.add_argument("--type", choices=("photo", "signature"), default="photo")
    p.add_argument("--face", help="normalised face box left,top,width,height")
    p.add_argument("--rekognition", action="store_true",
                   help="detect the face with Amazon Rekognition (uses your AWS credentials)")
    p.add_argument("--specs", type=Path, default=ROOT / "data" / "exam_specs.json")
    p.add_argument("-o", "--output", type=Path)
    args = p.parse_args()

    specs = load_exam_specs(args.specs)
    if args.exam not in specs:
        p.error(f"unknown exam; choose from {', '.join(specs)}")
    exam = specs[args.exam]
    doc = exam.doc(args.type)

    try:
        img = load_image(args.input.read_bytes(), doc.background)
        if args.type == "signature":
            result = process_signature(img, doc)
        else:
            face_box, warnings = None, []
            if args.face:
                face_box = tuple(float(v) for v in args.face.split(","))
            elif args.rekognition:
                import boto3
                resp = boto3.client("rekognition").detect_faces(
                    Image={"Bytes": to_detection_jpeg(img)}, Attributes=["ALL"])
                check = evaluate_faces(resp["FaceDetails"], exam.thresholds)
                if check.errors:
                    print("FAILED:", *check.errors, sep="\n  ")
                    return 1
                face_box, warnings = check.face_box, check.warnings
            result = process_photo(img, doc, face_box=face_box)
            result.warnings[:0] = warnings
    except ProcessingError as exc:
        print("FAILED:", exc)
        return 1

    out = args.output or args.input.with_name(f"{args.input.stem}_{args.exam}_{args.type}.jpg")
    out.write_bytes(result.data)
    print(f"Saved {out}  {result.width}x{result.height}px  {result.size_kb} KB  q={result.quality}")
    if not exam.verified:
        print("NOTE: this exam's rules are unverified placeholders — check the official notification.")
    for w in result.warnings:
        print("WARNING:", w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
