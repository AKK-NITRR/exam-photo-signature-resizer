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

## Phase 5 — More documents: passport, visa, ID cards
Goal: one site, three tabs (Exams · Passport & visa · ID cards), every rule traced to an
official source. Research log with sources: `data/SOURCES.md`. Sample: `design/mockup-multi-category.html`.
- [x] Research official rules (IBPS, SSC, UPSC, MPSC, PAN, Aadhaar, passport, US visa, OCI, DL)
- [x] Dropped: Aadhaar (photo cannot be uploaded online), Schengen (varies by country; user decision)
- [x] Spec model: `category`, optional photo/signature, `verification` level, source, notes, file name
- [x] Correct exam values (SSC signature only; UPSC 20–200 KB photo, triple signature; MPSC replaces sample)
- [x] Add PAN, driving licence, Indian passport (child, printed), US visa, OCI
- [x] Frontend: category tabs, per-service notes, only offer document types a service accepts
- [x] Tests + local preview against the live API
- [x] Deploy (approved 2026-12-06)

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
- 2026-12-06: Phase 5 started. Pendrive image now lives at AK_PD/amank/ExamResizer.sparsebundle
  (mount: `hdiutil attach /Volumes/AK_PD/amank/ExamResizer.sparsebundle`).
- 2026-12-06: Phase 5 built locally: spec model (category, optional docs, verification level,
  source, notes, fileName), 9 services with sourced rules, `seed --prune` (removes STATE_PSC_SAMPLE),
  category tabs in the UI. 94 tests (incl. every service meets its px/KB rules). Previewed with a
  local /exams stub. Not deployed yet.
- 2026-12-06: Phase 5 deployed. 9 services live, STATE_PSC_SAMPLE pruned, CloudFront invalidated.
  Smoke test passed; live signature jobs in range for SSC (472×157, 18.8 KB), UPSC (450×450, 28.2 KB),
  MPSC (sign.jpg, 12.3 KB), PAN (9.3 KB ≤10), DL (11.0 KB), OCI (600×200). Photos still need a real face test.
- 2026-12-06: Row 01 service picker changed from a native <select> (macOS draws it as a see-through,
  offset glass menu) to compact pills with the full name underneath; `shortName` added to each
  service. Deployed; live /exams returns short names, site serves the pills build.
- 2026-12-06: MPSC removed at user request (MPPSC considered as a replacement but dropped: its official
  template wants one combined photo+signature sheet, and its KB limit was only seen in a search summary).
  Now 8 services. Pills kept on one line (no wrap, sideways scroll if ever too wide). 92 tests pass.
  Local preview checked on desktop and mobile. Deployed: MPSC row pruned, live /exams returns 8 services, site serves the new build.
