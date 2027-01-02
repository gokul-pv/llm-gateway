#!/usr/bin/env bash
# Run once in AWS CloudShell, signed in as the owner of the account. Safe to run again.
#
#   ./deploy/aws/bootstrap.sh
#
# Makes what must exist before GitHub can create the rest:
#   1. an email when the account costs more than $20 in a month
#   2. a private place for Terraform's notes about what it made (its "state")
#   3. a role that only this repository's "aws" environment on GitHub can take. No password is stored
# It costs less than a cent a month and stays when everything else is removed.
set -euo pipefail

export AWS_REGION=eu-central-1 AWS_PAGER=""
# GitHub puts these numbers into the identity of each run, so somebody who takes over the name later
# gets nothing. From https://api.github.com/repos/gokul-pv/llm-gateway (2026-12-31).
REPOSITORY="gokul-pv@25975535/llm-gateway@1515096805"
ROLE=github-llm-gateway-deploy
BOUNDARY=github-llm-gateway-boundary
GITHUB=token.actions.githubusercontent.com
TAGS="Key=Project,Value=llm-gateway-bootstrap" # not the tag that remove.sh looks for

account=$(aws sts get-caller-identity --query Account --output text)
bucket="llm-gateway-state-$account"

read -rp "Email address for the cost alarm: " email
[[ $email =~ ^[^[:space:]\"]+@[^[:space:]\"]+$ ]] || { echo "This is no email address." >&2; exit 1; }

echo "== alarm at \$20"
# AWS counts costs with a delay of 8 to 12 hours, so this does not replace removing things.
aws budgets delete-budget --account-id "$account" --budget-name llm-gateway 2>/dev/null || true
notice() {
  echo "{\"Notification\":{\"NotificationType\":\"$1\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":$2},
    \"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"$email\"}]}"
}
aws budgets create-budget --account-id "$account" \
  --budget '{"BudgetName":"llm-gateway","BudgetType":"COST","TimeUnit":"MONTHLY","BudgetLimit":{"Amount":"20","Unit":"USD"}}' \
  --notifications-with-subscribers "[$(notice ACTUAL 50),$(notice ACTUAL 100),$(notice FORECASTED 100)]"

echo "== place for Terraform's state"
if ! aws s3api head-bucket --bucket "$bucket" 2>/dev/null; then
  aws s3api create-bucket --bucket "$bucket" --create-bucket-configuration "LocationConstraint=$AWS_REGION" >/dev/null
fi
aws s3api put-public-access-block --bucket "$bucket" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-versioning --bucket "$bucket" --versioning-configuration Status=Enabled
aws s3api put-bucket-tagging --bucket "$bucket" --tagging "TagSet=[{$TAGS}]"

echo "== GitHub may ask for an identity"
provider="arn:aws:iam::$account:oidc-provider/$GITHUB"
if aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$provider" >/dev/null 2>&1; then
  # Another project of yours may use it too, so only this is added.
  aws iam add-client-id-to-open-id-connect-provider --open-id-connect-provider-arn "$provider" \
    --client-id sts.amazonaws.com
else
  aws iam create-open-id-connect-provider --url "https://$GITHUB" --client-id-list sts.amazonaws.com \
    --tags "$TAGS" >/dev/null
fi

echo "== the most that any role made by Terraform can do"
# Without this limit the deploy role could make itself an administrator: it makes roles.
boundary="arn:aws:iam::$account:policy/$BOUNDARY"
limit='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Resource":"*","Action":[
  "ec2:*","ecr:*","eks:*","eks-auth:*","elasticloadbalancing:*","autoscaling:*","kms:Decrypt","kms:DescribeKey"]}]}'
if ! aws iam get-policy --policy-arn "$boundary" >/dev/null 2>&1; then
  aws iam create-policy --policy-name "$BOUNDARY" --policy-document "$limit" --tags "$TAGS" >/dev/null
fi

echo "== the role for GitHub"
trust='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Federated":"'$provider'"},
  "Action":"sts:AssumeRoleWithWebIdentity","Condition":{"StringEquals":{
    "'$GITHUB':aud":"sts.amazonaws.com",
    "'$GITHUB':sub":"repo:'$REPOSITORY':environment:aws",
    "'$GITHUB':ref":"refs/heads/main"}}}]}'
if aws iam get-role --role-name "$ROLE" >/dev/null 2>&1; then
  aws iam update-assume-role-policy --role-name "$ROLE" --policy-document "$trust"
else
  aws iam create-role --role-name "$ROLE" --assume-role-policy-document "$trust" \
    --max-session-duration 7200 --tags "$TAGS" >/dev/null
fi
ours="arn:aws:iam::$account:role/llm-gateway-*" # the deploy role has another name, so it cannot change itself
rights='{"Version":"2012-10-17","Statement":[
  {"Sid":"State","Effect":"Allow","Action":["s3:ListBucket","s3:GetObject","s3:PutObject","s3:DeleteObject"],
   "Resource":["arn:aws:s3:::'$bucket'","arn:aws:s3:::'$bucket'/*"]},
  {"Sid":"OneRegion","Effect":"Allow","Resource":"*",
   "Condition":{"StringEquals":{"aws:RequestedRegion":"'$AWS_REGION'"}},
   "Action":["ec2:*","eks:*","elasticloadbalancing:*","rds:*","autoscaling:Describe*",
     "kms:CreateKey","kms:CreateAlias","kms:DeleteAlias","kms:UpdateAlias","kms:Describe*","kms:Get*","kms:List*",
     "kms:TagResource","kms:UntagResource","kms:ScheduleKeyDeletion","kms:UpdateKeyDescription",
     "secretsmanager:CreateSecret","secretsmanager:TagResource","secretsmanager:DescribeSecret"]},
  {"Sid":"Worldwide","Effect":"Allow","Action":["cloudfront:*","tag:GetResources"],"Resource":"*"},
  {"Sid":"RolesOnlyWithTheLimit","Effect":"Allow","Resource":"'$ours'",
   "Condition":{"StringEquals":{"iam:PermissionsBoundary":"'$boundary'"}},
   "Action":["iam:CreateRole","iam:AttachRolePolicy","iam:DetachRolePolicy","iam:PutRolePolicy","iam:DeleteRolePolicy"]},
  {"Sid":"Roles","Effect":"Allow","Resource":"'$ours'",
   "Action":["iam:GetRole","iam:DeleteRole","iam:TagRole","iam:UntagRole","iam:GetRolePolicy","iam:ListRolePolicies",
     "iam:ListAttachedRolePolicies","iam:ListInstanceProfilesForRole"]},
  {"Sid":"GiveRoles","Effect":"Allow","Action":"iam:PassRole","Resource":"'$ours'",
   "Condition":{"StringEquals":{"iam:PassedToService":["eks.amazonaws.com","ec2.amazonaws.com","pods.eks.amazonaws.com"]}}},
  {"Sid":"RolesOfAwsItself","Effect":"Allow","Action":["iam:CreateServiceLinkedRole","iam:GetRole"],
   "Resource":"arn:aws:iam::'$account':role/aws-service-role/*"}]}'
aws iam put-role-policy --role-name "$ROLE" --policy-name deploy --policy-document "$rights"

echo
echo "Done. AWS sent an email to $email if it is new: confirm it if it asks."
echo "On GitHub, in the environment \"aws\", set the variable AWS_ACCOUNT to $account"
