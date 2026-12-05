#!/usr/bin/env bash
# Build and deploy everything: backend stack → exam specs → frontend → CDN cache.
#
#   ./deploy.sh              # full deploy (asks to confirm the CloudFormation changeset)
#   ./deploy.sh --frontend   # only rebuild/upload the frontend
#   ./deploy.sh --yes        # no changeset prompt (used by CI)
#
# Uses your configured AWS credentials (aws configure). Never put keys in this repo.
set -euo pipefail

cd "$(dirname "$0")"
STACK="${STACK_NAME:-exam-resizer}"
REGION="${AWS_REGION:-$(aws configure get region 2>/dev/null || echo ap-southeast-2)}"
FRONTEND_ONLY=false
CONFIRM=()
for arg in "$@"; do
  case "$arg" in
    --frontend) FRONTEND_ONLY=true ;;
    --yes) CONFIRM=(--no-confirm-changeset --no-fail-on-empty-changeset) ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

need() { command -v "$1" >/dev/null || { echo "Missing '$1' — see README › Setup." >&2; exit 1; }; }
need aws; need npm; need python3
$FRONTEND_ONLY || { need sam; need docker; docker info >/dev/null 2>&1 || { echo "Docker is not running." >&2; exit 1; }; }

output() {
  aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}

# Resolve whatever the CLI is signed in with (including `aws login` sessions) into
# short-lived env credentials, so sam, boto3 scripts and the CLI all use the same identity.
CRED_PROFILE="${AWS_PROFILE:-}"
refresh_creds() {
  local creds
  if creds="$(env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN \
      aws configure export-credentials --format env ${CRED_PROFILE:+--profile "$CRED_PROFILE"} 2>/dev/null)"; then
    unset AWS_PROFILE
    eval "$creds"
  fi
}
refresh_creds

echo "▶ Account $(aws sts get-caller-identity --query Account --output text), region $REGION, stack $STACK"

if ! $FRONTEND_ONLY; then
  echo "▶ Running tests"
  python3 -m pytest -q

  echo "▶ sam build"
  sam build

  echo "▶ sam deploy"
  sam deploy --stack-name "$STACK" --region "$REGION" ${CONFIRM[@]+"${CONFIRM[@]}"}

  refresh_creds  # the image push can outlast short-lived credentials
  echo "▶ Seeding ExamSpecs"
  python3 scripts/seed_exam_specs.py --stack "$STACK" --region "$REGION" --prune
fi

API_URL="$(output ApiUrl)"
BUCKET="$(output FrontendBucketName)"
DIST_ID="$(output DistributionId)"
SITE_URL="$(output WebsiteUrl)"

echo "▶ Building frontend"
(
  cd frontend
  if [ -f package-lock.json ]; then npm ci; else npm install; fi
  npm run build
)
printf '{"apiUrl":"%s"}\n' "$API_URL" > frontend/dist/config.json

echo "▶ Uploading to s3://$BUCKET"
# Hashed assets: cache for a year. index.html and config.json: always revalidate.
aws s3 sync frontend/dist "s3://$BUCKET" --delete --region "$REGION" \
  --exclude index.html --exclude config.json --cache-control "public,max-age=31536000,immutable"
aws s3 cp frontend/dist/index.html "s3://$BUCKET/index.html" --region "$REGION" --cache-control "no-cache"
aws s3 cp frontend/dist/config.json "s3://$BUCKET/config.json" --region "$REGION" --cache-control "no-cache"

echo "▶ Invalidating CloudFront cache"
aws cloudfront create-invalidation --distribution-id "$DIST_ID" \
  --paths /index.html /config.json --query Invalidation.Id --output text

echo
echo "✅ Done."
echo "   Website: $SITE_URL   (first deploy: CloudFront can take ~5 min to go live)"
echo "   API:     $API_URL"
