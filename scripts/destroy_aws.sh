#!/usr/bin/env bash
# Delete what scripts/deploy_aws.sh created: the SAM stack (tables and their data included)
# and the Amplify app. Asks before deleting. Same settings as deploy_aws.sh.
set -euo pipefail

PROFILE=${PROFILE:-shaadi}
REGION=${REGION:-ap-south-1}
STACK=${STACK:-shaadi-seating-solver}
APP_NAME=${APP_NAME:-shaadi-seating-solver}
export AWS_PROFILE=$PROFILE AWS_REGION=$REGION SAM_CLI_TELEMETRY=0

command -v sam >/dev/null || ! command -v sam.cmd >/dev/null || sam() { sam.cmd "$@"; }

echo "Account: $(aws sts get-caller-identity --query Arn --output text)"
echo "This deletes the stack '$STACK' in $REGION (every table and its data) and the Amplify app '$APP_NAME'."
read -r -p "Type delete to go on: " ANSWER
[ "$ANSWER" = delete ] || { echo "Nothing deleted."; exit 0; }

APP_ID=$(aws amplify list-apps --query "apps[?name=='$APP_NAME'].appId | [0]" --output text)
if [ -n "$APP_ID" ] && [ "$APP_ID" != None ]; then
  aws amplify delete-app --app-id "$APP_ID" >/dev/null && echo "Deleted the Amplify app $APP_ID"
fi
sam delete --stack-name "$STACK" --region "$REGION" --no-prompts
echo "Done. SAM's artifact bucket stack (aws-sam-cli-managed-default) is kept; delete it in CloudFormation if you no longer use SAM."
