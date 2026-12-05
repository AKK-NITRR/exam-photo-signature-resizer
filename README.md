# Document Photo & Signature Resizer

Upload a photo or signature, pick a form — an Indian government exam (IBPS, SSC, UPSC),
a passport or visa photo (Indian passport for a child, US visa, OCI) or an ID card (PAN,
driving licence) — and download a file that meets its rules — exact pixels, KB range, JPEG. Photos
are **face-aware**: Amazon Rekognition finds the face, the crop keeps the whole head with
headroom, and quality checks (eyes open, no sunglasses, head pose, blur, lighting) are
shown as warnings.

Built as a cloud-native, serverless AWS app with infrastructure as code (SAM), a
containerised image-processing Lambda, least-privilege IAM, CI, and privacy by default
(every user file is deleted within 24 hours).

> Every rule in `data/exam_specs.json` is traced to an official source in
> [`data/SOURCES.md`](data/SOURCES.md). Rules change; see [Rules and sources](#rules-and-sources).

## Architecture

```mermaid
flowchart LR
  U[Student's browser] -->|HTTPS| CF[CloudFront + OAC]
  CF --> FB[(S3 frontend bucket<br/>React/Vite build)]
  U -->|GET /exams<br/>POST /upload-url<br/>GET /status/:id| API[API Gateway HTTP API<br/>throttled, access logs]
  API --> L1[Lambda: upload_url]
  API --> LS[Lambda: status]
  API --> LE[Lambda: exams]
  L1 -->|create job| JT[(DynamoDB Jobs<br/>TTL 24h)]
  L1 -->|read rules| ET[(DynamoDB ExamSpecs)]
  LE --> ET
  L1 -.pre-signed POST<br/>type + size limited.-> U
  U -->|upload image| IB[(S3 input bucket<br/>expires 1 day)]
  IB -->|ObjectCreated uploads/*| L2[Lambda 2: processor<br/>container image, Pillow]
  L2 -->|DetectFaces| RK[Amazon Rekognition]
  L2 --> ET
  L2 -->|status, warnings, result| JT
  L2 -->|compliant JPEG| OB[(S3 output bucket<br/>expires 1 day)]
  L2 -.failed events.-> DLQ[SQS DLQ]
  LS --> JT
  LS -.pre-signed GET.-> U
  U -->|download| OB
  L1 & LS & LE & L2 --> CW[CloudWatch Logs + X-Ray + alarms]
```

**Processing pipeline (Lambda 2)**

1. Fix EXIF rotation; flatten transparency onto the background colour.
2. Photo only: send an upright, downscaled JPEG to Rekognition `DetectFaces`.
   Exactly one face is required, and sunglasses are rejected. Eyes closed, head
   roll/yaw/pitch, sharpness, brightness and a tiny face produce warnings. Thresholds are
   per exam in DynamoDB.
3. Face-aware crop to the exam's aspect ratio: the face box fills `faceHeightRatio` of the
   height, its centre sits at `faceCenterY` (slightly above middle), and at least
   `minHeadroomRatio` face-heights stay above it. Parts outside the photo are padded with
   the background colour instead of cutting the head.
4. Resize to exact pixels (Lanczos), then binary-search the JPEG quality for the highest
   quality inside the KB window. The window is computed so the file passes whether a
   portal counts 1 KB as 1000 or 1024 bytes.
5. Write to the output bucket, delete the original, and mark the job `DONE` with warnings.
   Duplicate S3 events are ignored through a conditional DynamoDB update.

**Signature mode:** no face detection. Auto-contrast, find the ink (ignoring paper colour,
shadows and specks), trim the whitespace with a small margin, pad to the aspect ratio,
resize and compress.

**Manual adjust:** the frontend opens `react-easy-crop` on the original image. The chosen
pixel rectangle is sent with a new job, and the processor uses it instead of the
automatic crop. Face checks still run, but only as warnings.

## Repository layout

```
backend/imaging/          pure-Python image logic (no AWS): specs, face checks, crop, compress
backend/functions/api/    upload_url.py, status.py, exams.py (zip Lambdas)
backend/functions/processor/  app.py + Dockerfile (container Lambda)
backend/tests/            pytest suite (63 tests, generated sample images, fake AWS clients)
data/exam_specs.json      service rules (exams, passport/visa, ID) → seeded into DynamoDB
data/SOURCES.md           where each rule came from and when it was checked
frontend/                 React + Vite app
scripts/                  seed_exam_specs.py, process_local.py
template.yaml             SAM / CloudFormation for everything
deploy.sh                 test → build → deploy → seed → upload frontend → invalidate CDN
.github/workflows/ci.yml  lint, tests, SAM lint, frontend build, opt-in OIDC deploy
```

## Setup

This copy lives on the **AK_PD** pendrive, inside an APFS disk image
(`AK_PD/ExamResizer.sparsebundle`). The image is needed because the pendrive is exFAT,
which cannot hold the symlinks and permissions that Python venvs and `node_modules` use.
Node 22, AWS CLI, SAM CLI and the Python venv are all inside it.

1. Plug in the pendrive and double-click `ExamResizer.sparsebundle` (it mounts at
   `/Volumes/ExamResizer`). Before unplugging, eject **ExamResizer** first, then **AK_PD**.
2. In a terminal, load the tools:

   ```bash
   source /Volumes/ExamResizer/tools/env.sh
   ```

3. Configure AWS credentials yourself (never commit or paste keys anywhere):

   ```bash
   aws configure
   ```

   Use an IAM user or SSO profile with permission to deploy CloudFormation, and region
   `ap-southeast-2`.
4. Install **Docker Desktop** (needed only for `sam build` of the container Lambda). It has
   to be installed on the Mac itself. To save Mac disk space, you can move its disk image
   to the pendrive under Settings › Resources › Disk image location, but Docker then
   needs the pendrive mounted to start.

### Run locally (no AWS)

```bash
cd /Volumes/ExamResizer/exam-resizer
python -m pytest -q                                   # 63 tests
python scripts/process_local.py my_photo.jpg --exam SSC_CGL --type photo --face 0.35,0.2,0.3,0.32
python scripts/process_local.py my_sign.jpg --exam IBPS_PO --type signature
python scripts/seed_exam_specs.py --dry-run            # validate exam rules
```

`--face` is the normalised face box (left, top, width, height). Without it the photo is
centre-cropped. With `--rekognition` the script calls the real Rekognition API (billable).

### Deploy

```bash
./deploy.sh
```

The script runs the tests, `sam build`, `sam deploy` (it shows the change set and asks you
to confirm), seeds ExamSpecs, builds the frontend, writes `config.json` with the API URL,
uploads to S3 and invalidates CloudFront. It prints the website URL at the end.
`./deploy.sh --frontend` redeploys only the UI. Check a live stack end to end with
`python scripts/smoke_test.py <ApiUrl>` (one Rekognition call).

To develop the UI against a deployed API, put the `ApiUrl` output into
`frontend/public/config.json` and run `npm run dev` inside `frontend/`. CORS already allows
`http://localhost:5173`.

**Tear down** (deletes everything; the S3 buckets must be empty first):

```bash
aws s3 rm s3://$(aws cloudformation describe-stacks --stack-name exam-resizer --query "Stacks[0].Outputs[?OutputKey=='FrontendBucketName'].OutputValue" --output text) --recursive
sam delete --stack-name exam-resizer
```

### CI deploys (optional)

`.github/workflows/ci.yml` lints, tests, validates the template and builds the frontend on
every push and PR. Deploys are manual (**Run workflow** with `deploy: true`) and use
**GitHub OIDC**, so no AWS keys are stored in GitHub. Create an IAM role that trusts
`token.actions.githubusercontent.com` for your repo, then save its ARN as the repository
variable `AWS_DEPLOY_ROLE_ARN`.

## Rules and sources

Each service in `data/exam_specs.json` has a `category` (`exam`, `passport_visa`, `id`), a
`verification` level and a `source`:

| Level | Meaning | UI |
|---|---|---|
| `official` | read in the official notice or guide | green "checked against the official notice" |
| `official-summary` | official source seen only via a search summary (site blocked automated access) | amber "double-check", plus a warning on every result |
| `placeholder` | not checked | amber "unverified placeholder", plus a warning |

| Service | Photo | Signature | Level |
|---|---|---|---|
| IBPS PO 2026 | 200×230, 20–50 KB | 140×60, 10–20 KB | official |
| SSC CGL 2026 | — (live photo in SSC form) | ≈6×2 cm → 472×157 @200 DPI, 10–20 KB | official |
| UPSC CSE 2026 | 20–200 KB, face ≥75% (no px set; tool uses 413×531) | 3 signatures stacked, 350–500 px (450×450), 20–100 KB | official |
| Indian passport, child <4 | 35×45 mm print → 413×531 @300 DPI | — | official |
| US visa | 600×600, ≤240 KB | — | official-summary |
| OCI | 600×600 (200–900 px), ≤200 KB | 600×200 (3:1), ≤200 KB | official-summary |
| PAN (Protean) | 3.5×2.5 cm → 197×276 @200 DPI, ≤20 KB | 2×4.5 cm → 354×157, ≤10 KB | official |
| Driving licence (Sarathi) | 420×525, 10–20 KB | 256×64, 10–20 KB | official-summary |

Where a source gives only cm/mm, the pixel size is our conversion and says so in the notes.
`fileName` sets the download name when a portal requires one (UPSC `photo`/`signature`). Aadhaar is not offered: UIDAI only updates photos in person.

To change rules, edit the JSON, update `data/SOURCES.md`, then run
`python scripts/seed_exam_specs.py --prune` (or `./deploy.sh`); `--prune` deletes rows that are
no longer in the file. The face-framing values (`faceHeightRatio`, `faceCenterY`) and the
Rekognition thresholds are engineering defaults, not official rules.

## Cost notes

Region `ap-southeast-2` (Sydney; Free-plan projects can only use the Region picked at signup, so change `samconfig.toml` if yours differs). Figures are approximate; check the
[AWS pricing pages](https://aws.amazon.com/pricing/) for current numbers. AWS accounts
created after 15 July 2025 get a credit-based free plan instead of the old 12-month free
tier.

| Service | Usage for a portfolio demo | Expected cost |
|---|---|---|
| Lambda (arm64) | a few thousand invocations | always-free tier (1M requests, 400k GB-s) |
| API Gateway HTTP API | a few thousand calls | ~$1 per million after any free tier |
| DynamoDB | 2 tables × 2 RCU / 2 WCU provisioned | inside the always-free 25 RCU / 25 WCU |
| S3 | a few MB; files expire in 1 day | cents |
| CloudFront | low traffic | always-free 1 TB/month |
| **Rekognition DetectFaces** | 1 call per photo | **~$1 per 1,000 images** after the free allowance; the main variable cost |
| **ECR** (container image ~200 MB) | 1 image | free up to 500 MB on the free tier, then ~$0.10/GB-month |
| CloudWatch Logs / X-Ray / alarms | 7-day retention, 2 alarms | inside the free tier for demo traffic |
| SQS DLQ | ~0 messages | free |

API throttling (10 req/s, burst 20) caps runaway costs. Tip: set an AWS Budget alert at
$1 for peace of mind. Running `sam delete` removes everything.

## Security & privacy

- All buckets are private (Block Public Access, owner-enforced, SSE-S3, TLS-only policies).
  The frontend is served only through CloudFront Origin Access Control.
- Uploads use a pre-signed **POST** that S3 enforces itself: one key per job, JPEG/PNG
  content type, max 10 MB, valid for 5 minutes.
- Each Lambda has its own IAM role scoped to the exact table, the bucket prefix and the
  actions it uses. `rekognition:DetectFaces` has no resource-level permissions, so it
  uses `*`.
- The original is deleted right after processing. The lifecycle rules delete anything
  left after 1 day, and DynamoDB TTL removes job records after 24 hours.
- Decompression-bomb guard (50 MP), input validation on every API field, and a jobId
  format check on the status route.

## Resume bullet points

- Built a serverless, event-driven image pipeline on AWS (API Gateway, Lambda, S3 events,
  DynamoDB, Rekognition, CloudFront), fully defined in AWS SAM, that turns user uploads
  into exam-compliant photos and signatures for SSC, UPSC and IBPS applications.
- Implemented face-aware cropping with Amazon Rekognition (pose, eyes, sunglasses,
  sharpness and brightness checks), plus a binary-search JPEG encoder that hits exact pixel
  dimensions and KB ranges.
- Packaged the Pillow processing Lambda as an arm64 (Graviton) container image, with an
  SQS dead-letter queue, idempotent processing via DynamoDB conditional writes, X-Ray
  tracing and CloudWatch alarms.
- Applied least-privilege IAM per function, size-limited pre-signed S3 POST uploads,
  private buckets behind CloudFront OAC, and privacy-by-design 24-hour data expiry
  (S3 lifecycle + DynamoDB TTL).
- Set up CI/CD in GitHub Actions (ruff, 63 pytest tests with generated fixtures and fake
  AWS clients, SAM lint, frontend build) with an opt-in deploy through GitHub OIDC (no
  stored keys) and a one-command `deploy.sh`.
- Designed for free-tier operation (provisioned DynamoDB within the always-free tier,
  API throttling, 7-day log retention, Graviton) and documented the costs.
