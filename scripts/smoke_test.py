#!/usr/bin/env python3
"""End-to-end check of a deployed stack: /exams, upload, processing, status, download.

  python scripts/smoke_test.py https://xxxx.execute-api.<region>.amazonaws.com

Uses generated images (a signature, and a photo with no real face), so it costs one
Rekognition call. No AWS credentials needed — it only talks to the public API.
"""
from __future__ import annotations

import io
import json
import sys
import time
import urllib.request
import uuid

from PIL import Image, ImageDraw


def call(url, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def multipart(fields, file_bytes, content_type):
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
             for k, v in fields.items()]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="x"\r\n'
                 f'Content-Type: {content_type}\r\n\r\n'.encode() + file_bytes + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def jpeg(img):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def sample(doc_type):
    if doc_type == "signature":
        img = Image.new("RGB", (800, 400), (245, 243, 238))
        ImageDraw.Draw(img).line([(250, 250), (330, 180), (400, 260), (500, 190), (560, 240)],
                                 fill=(20, 20, 60), width=7)
    else:
        img = Image.new("RGB", (600, 800), (200, 205, 210))
        ImageDraw.Draw(img).ellipse((200, 200, 400, 440), fill=(224, 172, 140))
    return jpeg(img)


def run(api, exam_id, doc_type):
    status, body = call(f"{api}/upload-url", method="POST",
                        data=json.dumps({"examId": exam_id, "docType": doc_type,
                                         "contentType": "image/jpeg"}).encode(),
                        headers={"Content-Type": "application/json"})
    assert status == 201, (status, body)
    job = json.loads(body)
    data, ctype = multipart(job["upload"]["fields"], sample(doc_type), "image/jpeg")
    status, body = call(job["upload"]["url"], data=data, headers={"Content-Type": ctype},
                        method="POST")
    assert status in (200, 204), ("S3 upload", status, body[:300])

    for _ in range(40):
        status, body = call(f"{api}/status/{job['jobId']}")
        result = json.loads(body)
        if result["status"] in ("DONE", "FAILED"):
            break
        time.sleep(1.5)
    print(f"{doc_type:9} -> {result['status']}", result.get("error") or "")
    if result["status"] == "DONE":
        r = result["result"]
        status, img = call(r["downloadUrl"])
        size = Image.open(io.BytesIO(img)).size
        print(f"           {r['widthPx']}x{r['heightPx']} px, {r['sizeKb']} KB "
              f"(allowed {r['minKb']}-{r['maxKb']}), download {status}, file {size}")
    for w in result.get("warnings", []):
        print("           warning:", w)
    return result


def main():
    api = sys.argv[1].rstrip("/")
    status, body = call(f"{api}/exams")
    exams = json.loads(body)["exams"]
    print(f"/exams -> {status}, {len(exams)} exams: {', '.join(e['examId'] for e in exams)}")
    sig = run(api, "IBPS_PO", "signature")
    photo = run(api, "IBPS_PO", "photo")
    ok = sig["status"] == "DONE" and photo["status"] in ("DONE", "FAILED")
    print("SMOKE TEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
