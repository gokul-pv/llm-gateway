#!/usr/bin/env bash
# Removes everything that costs money and then looks for leftovers. Used by the remove workflow.
# Needs an AWS identity and "terraform init". Safe to run again. All data is lost.
set -euo pipefail
cd "$(dirname "$0")/../terraform"
export AWS_REGION=eu-central-1 AWS_PAGER=""

vpc=$(terraform output -raw vpc 2>/dev/null || true)

# AWS sometimes leaves these behind in the network. They cost nothing, but block its removal.
tidy() {
  [[ -n $vpc ]] || return 0
  for card in $(aws ec2 describe-network-interfaces --output text --query 'NetworkInterfaces[].NetworkInterfaceId' \
    --filters "Name=vpc-id,Values=$vpc" Name=status,Values=available); do
    aws ec2 delete-network-interface --network-interface-id "$card" || true
  done
  for group in $(aws ec2 describe-security-groups --output text --query 'SecurityGroups[].GroupId' \
    --filters "Name=vpc-id,Values=$vpc" 'Name=group-name,Values=CloudFront-VPCOrigins-Service-SG*,eks-cluster-sg-*'); do
    aws ec2 delete-security-group --group-id "$group" || true
  done
}

if ! terraform destroy -auto-approve -input=false; then
  echo "== something was in the way. Tidying up, then once more"
  tidy
  terraform destroy -auto-approve -input=false
fi

# Prints what still has our tag. AWS lists some things for a while after they are gone.
leftovers() {
  local region found arn state
  for region in "$AWS_REGION" us-east-1; do # CloudFront is listed in the second
    found=$(aws resourcegroupstaggingapi get-resources --region "$region" --output text \
      --tag-filters Key=Project,Values=llm-gateway --query 'ResourceTagMappingList[].[ResourceARN]') || return 1
    for arn in $found; do
      case $arn in
        *:kms:*:key/*) # waits 7 days for its deletion, at no cost
          [[ $(aws kms describe-key --key-id "$arn" --query KeyMetadata.KeyState --output text) == PendingDeletion ]] && continue ;;
        *:ec2:*:instance/*)
          # A filter, because asking for a machine that is gone would be an error like any other.
          state=$(aws ec2 describe-instances --filters "Name=instance-id,Values=${arn##*/}" --output text \
            --query 'Reservations[].Instances[].State.Name') || return 1
          [[ $state =~ ^(terminated)?$ ]] && continue ;;
      esac
      echo "$arn"
    done
  done
}

for _ in {1..20}; do
  left=$(leftovers)
  [[ -n $left ]] || { echo "Nothing is left."; exit 0; }
  sleep 30
done
echo "STILL THERE, and perhaps costing money:" >&2
echo "$left" >&2
exit 1
