# Exam Photo & Signature Resizer — Project Plan

Cloud-native (AWS serverless, SAM) tool that turns a student's photo or signature into a
file that meets an Indian government exam's upload rules (pixels, KB range, format).

Legend: `[x]` done · `[ ]` to do · `[!]` needs you (the owner)

## Phase 1 — Image logic, tested locally (no AWS)
- [x] Project structure
- [x] `data/exam_specs.json` with **placeholder** rules (marked `verified: false`)
- [x] `backend/imaging/specs.py` — load/validate specs, default face-check thresholds
- [x] `backend/imaging/core.py` — EXIF fix, face-aware crop with padding, signature
      whitespace trim, exact resize, JPEG quality search into KB range
- [x] `backend/imaging/face_checks.py` — evaluate Rekognition `DetectFaces` output
- [x] pytest suite with generated sample images
- [x] `scripts/process_local.py` — try the pipeline on your own image offline

## Phase 2 — Backend on AWS (code written, not deployed)
- [x] Lambda 1 `upload_url.py`: pre-signed S3 POST (size-limited) + job in DynamoDB
- [x] `status.py` (GET /status/{jobId}) and `exams.py` (GET /exams)
- [x] Lambda 2 processor (container image, Pillow + Rekognition)
- [x] `Dockerfile` for Lambda 2
- [x] `template.yaml`: HTTP API, 4 Lambdas, 3 S3 buckets, 2 DynamoDB tables,
      CloudFront + OAC, lifecycle 1 day, TTL, least-privilege IAM, log retention
- [x] `scripts/seed_exam_specs.py`
- [x] Handler unit tests with fake AWS clients
- [x] `sam validate --lint` passes
- [x] `sam build` (Docker data on pendrive)
- [x] Deployed to ap-southeast-2 (Sydney) — stack `exam-resizer`
- [x] Live smoke test (`scripts/smoke_test.py`): upload → process → download works

## Phase 3 — Frontend (React + Vite)
- [x] Exam dropdown, photo/signature toggle, upload, live status polling
- [x] Preview with final KB + pixels, warnings, download button
- [x] Manual adjust with `react-easy-crop` (re-processes with your crop)
- [x] "Verify against the official notification" notice
- [x] `npm run build` passes (Node 22 on pendrive)

## Phase 4 — DevOps & docs
- [x] `deploy.sh` (build → deploy → seed → upload frontend → invalidate CDN)
- [x] GitHub Actions: tests + lint + frontend build; manual deploy job via OIDC
- [x] README: Mermaid architecture, setup, cost notes, resume bullets

## Things only you can do
- [x] AWS account + `aws configure` (IAM user works only in the project Region, Sydney)
- [!] Verify every exam value in `data/exam_specs.json` against the official
      notification, then set `"verified": true` for that exam (see README §Exam rules)
- [x] Docker Desktop installed, disk image on pendrive
- [!] Test the live site with your own real photo and signature
- [!] (Optional) Create the GitHub OIDC role for CI deploys

## Change log
- 2026-12-03: Phases 1–4 code written; 63 tests passing; template lint and frontend build pass.
- 2026-12-03: Moved project + tools (Node 22, AWS CLI, SAM CLI, venv) onto pendrive
  AK_PD inside APFS image ExamResizer.sparsebundle. ~/cloud project 1 is now a link to it.
- 2026-12-04: Free-plan project is locked to ap-southeast-2; moved from ap-south-1. Fixed pre-signed
  URLs to use the regional S3 endpoint (global endpoint 307s for new buckets). Live at
  https://d1y7nl0e12b50f.cloudfront.net
- 2026-12-04: UI redesign: "application form" layout, darkroom theme (cream sheet, ink buttons,
  safelight-red stamp + download), photo and signature slots side by side, drag-and-drop upload,
  built-by bar (Aman Kumar Khare, GitHub, email). Mockups in design/. Tested locally against the
  live API (signature end-to-end). Redeployed to CloudFront the same day.
- 2026-12-04: Files below an exam's minimum KB are now topped up: quality search goes to 100,
  then hidden JPEG comment bytes pad the file into the window (pixels unchanged). Signature
  crop warning no longer says "photo". 70 tests. Redeployed; smoke test: signature 11.0 KB (10–20).
  Header label changed from "FORM ER-01" to "FREE TOOL".
