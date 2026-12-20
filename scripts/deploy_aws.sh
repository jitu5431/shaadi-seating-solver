#!/usr/bin/env bash
# Deploy the whole system to YOUR OWN AWS account in one go: the backend (SAM stack) and the
# web page (Amplify Hosting), with CORS locked to the page's address.
#
#   scripts/deploy_aws.sh path/to/shaadi-deployer_accessKeys.csv   # first time: store the key
#   scripts/deploy_aws.sh                                          # later: reuse the stored key
#
# The .csv is the file IAM offers ("Download .csv file") when you create an access key. The
# script copies the key into ~/.aws/credentials under the profile $PROFILE and never prints it.
# Never commit the .csv, and never share it: anyone holding it controls your AWS account.
#
# Settings (environment variables): PROFILE (default shaadi), REGION (default ap-south-1),
# STACK (default shaadi-seating-solver), APP_NAME (default shaadi-seating-solver), and MAIL_FROM:
# the address seat confirmations are emailed from, verified in Amazon SES in the same region.
# Leave it out to send no emails. Give it on every deploy: without it, emails are turned off again.
# On Windows, run this in Git Bash.
# Run it again after changing the code: it updates the stack and redeploys the page.
set -euo pipefail

PROFILE=${PROFILE:-shaadi}
REGION=${REGION:-ap-south-1}
STACK=${STACK:-shaadi-seating-solver}
APP_NAME=${APP_NAME:-shaadi-seating-solver}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
export AWS_PROFILE=$PROFILE AWS_REGION=$REGION SAM_CLI_TELEMETRY=0

# The project's own Python 3.12 environment, if there is one: sam build needs 3.12 on the PATH.
export PATH="$ROOT/backend/.venv/bin:$ROOT/backend/.venv/Scripts:$PATH"
PY=$(command -v python3.12 || command -v python || true)
# Git Bash does not find sam.cmd by the name sam.
command -v sam >/dev/null || ! command -v sam.cmd >/dev/null || sam() { sam.cmd "$@"; }

say() { printf '\n== %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

# ---- 0. Tools ----
for tool in aws sam node npm curl; do
  command -v "$tool" >/dev/null || die "$tool is not installed (see README: Deploy your own copy)"
done
[ -n "$PY" ] && "$PY" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))' \
  || die "Python 3.12 is not installed (see README: Deploy your own copy)"
node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit(a>22||(a==22&&b>=12)?0:1)' \
  || die "Node.js 22.12 or later is needed (found $(node --version))"

# ---- 1. Credentials from the .csv, if one was given ----
if [ $# -ge 1 ]; then
  CSV=$1
  [ -f "$CSV" ] || die "no such file: $CSV"
  # IAM's file: a header line, then "AccessKeyId,SecretAccessKey". Strip a BOM and Windows line ends.
  LINE=$(sed -e '1s/^\xEF\xBB\xBF//' -e 's/\r$//' "$CSV" | awk 'NR==2')
  KEY_ID=$(printf '%s' "$LINE" | cut -d, -f1)
  SECRET=$(printf '%s' "$LINE" | cut -d, -f2)
  [[ $KEY_ID =~ ^AKIA[A-Z0-9]{16}$ ]] || die "$CSV does not look like an IAM access key file"
  [ -n "$SECRET" ] || die "$CSV has no secret access key"
  aws configure set aws_access_key_id "$KEY_ID" --profile "$PROFILE"
  aws configure set aws_secret_access_key "$SECRET" --profile "$PROFILE"
  unset KEY_ID SECRET LINE
  echo "Stored the key in ~/.aws/credentials as profile '$PROFILE'. You can delete the .csv now."
fi
aws configure set region "$REGION" --profile "$PROFILE"

say "Signed in as"
aws sts get-caller-identity --query Arn --output text \
  || die "AWS refused the key for profile '$PROFILE'. Pass your access key .csv: scripts/deploy_aws.sh path/to/file.csv"

QUOTA=$(aws lambda get-account-settings --query AccountLimit.ConcurrentExecutions --output text 2>/dev/null || echo "?")
if [ "$QUOTA" != "?" ] && [ "$QUOTA" -lt 50 ]; then
  echo "Note: this account may run only $QUOTA Lambda functions at once. The page's default solve fits;"
  echo "      for 8 parallel attempts, ask for 1000 in Service Quotas (README: Deploy your own copy)."
fi

# ---- 2. The Amplify app first, so the API can allow exactly its address ----
say "Amplify app '$APP_NAME'"
APP_ID=$(aws amplify list-apps --query "apps[?name=='$APP_NAME'].appId | [0]" --output text)
if [ -z "$APP_ID" ] || [ "$APP_ID" = None ]; then
  APP_ID=$(aws amplify create-app --name "$APP_NAME" --platform WEB --query app.appId --output text)
  echo "created $APP_ID"
else
  echo "reusing $APP_ID"
fi
# Checked every time: an earlier run may have stopped between the app and its branch.
if [ -z "$(aws amplify list-branches --app-id "$APP_ID" --query "branches[?branchName=='main'].branchName" --output text)" ]; then
  aws amplify create-branch --app-id "$APP_ID" --branch-name main --stage PRODUCTION >/dev/null
fi
ORIGIN="https://main.$APP_ID.amplifyapp.com"

# ---- 3. Backend ----
say "Backend: sam build and sam deploy (stack $STACK in $REGION; the first run takes a few minutes)"
cd "$ROOT/backend"
sam build
sam deploy --stack-name "$STACK" --region "$REGION" --resolve-s3 --capabilities CAPABILITY_IAM \
  --no-confirm-changeset --no-disable-rollback --no-fail-on-empty-changeset \
  --parameter-overrides "AllowedOrigin=$ORIGIN" ${MAIL_FROM:+"MailFrom=$MAIL_FROM"}
API=$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text)
echo "API: $API"
curl -fsS "$API/health" >/dev/null && echo "health check passed"

# ---- 4. Frontend ----
say "Frontend: build with VITE_API_URL=$API and upload to Amplify"
cd "$ROOT/frontend"
npm ci --no-audit --no-fund
VITE_API_URL=$API node scripts/check-api-url.mjs
VITE_API_URL=$API npm run build
"$PY" -c 'import shutil; shutil.make_archive("site", "zip", "dist")'
DEPLOY=$(aws amplify create-deployment --app-id "$APP_ID" --branch-name main --output json)
JOB=$(printf '%s' "$DEPLOY" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["jobId"])' | tr -d '\r')
UPLOAD=$(printf '%s' "$DEPLOY" | "$PY" -c 'import json,sys; print(json.load(sys.stdin)["zipUploadUrl"])' | tr -d '\r')
curl -fsS -T site.zip "$UPLOAD" >/dev/null
rm -f site.zip
aws amplify start-deployment --app-id "$APP_ID" --branch-name main --job-id "$JOB" >/dev/null
for _ in $(seq 1 60); do
  STATUS=$(aws amplify get-job --app-id "$APP_ID" --branch-name main --job-id "$JOB" --query job.summary.status --output text)
  case $STATUS in SUCCEED|FAILED|CANCELLED) break ;; esac
  sleep 5
done
[ "$STATUS" = SUCCEED ] || die "the Amplify deployment ended as $STATUS"

say "Done"
echo "Web page: $ORIGIN"
echo "API:      $API"
echo "Remove everything later with: scripts/destroy_aws.sh"
