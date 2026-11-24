#!/usr/bin/env bash
# Deploy Yojana Saathi to AWS (Mumbai region). Needs: AWS CLI + SAM CLI, and `aws configure` done.
set -euo pipefail
cd "$(dirname "$0")"
STACK=${STACK:-yojana-saathi}
REGION=${AWS_REGION:-ap-south-1}
sam build --template template.yaml
sam deploy --stack-name "$STACK" --region "$REGION" --resolve-s3 --capabilities CAPABILITY_IAM \
  --no-confirm-changeset --no-fail-on-empty-changeset
out() { aws cloudformation describe-stacks --stack-name "$STACK" --region "$REGION" \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
BUCKET=$(out SiteBucketName); DIST=$(out DistributionId); URL=$(out SiteUrl)
echo 'window.YS_CONFIG = { api: "/api" };' > frontend/config.js
aws s3 sync frontend/ "s3://$BUCKET/" --delete --exclude "film*" --region "$REGION"
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/*" >/dev/null
echo "Live at $URL"
