#!/usr/bin/env bash
# Run in AWS CloudShell after the first half of the deploy workflow, before you approve the second.
#
#   ./deploy/aws/send-secrets.sh
#
# Makes the key pair and the password of the programs' database user, asks for the two values of the
# GitHub app, and puts everything into the cluster. Nothing is written to a file or shown. No secret
# is in the arguments of a program, because other programs can see those.
#
# Run again, it changes only the two GitHub values: a new key pair would make all stored provider keys
# unreadable.
set -euo pipefail
set +x # never print what runs

export AWS_REGION=eu-central-1 AWS_PAGER=""
NAME=llm-gateway # of the cluster, the database, the KMS key and the namespace
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
export KUBECONFIG="$WORK/kubeconfig"

fail() {
  echo "$*" >&2
  exit 1
}

echo "== the way into the cluster"
me=$(aws sts get-caller-identity --query Arn --output text)
[[ $me == *:root ]] && fail "Sign in as a user or role: the cluster accepts no root user."
if [[ $me == *:assumed-role/* ]]; then # the role itself, not this one visit
  role=${me#*:assumed-role/}
  me=$(aws iam get-role --role-name "${role%%/*}" --query Role.Arn --output text)
fi
if ! aws eks describe-access-entry --cluster-name "$NAME" --principal-arn "$me" >/dev/null 2>&1; then
  aws eks create-access-entry --cluster-name "$NAME" --principal-arn "$me" >/dev/null
fi
aws eks associate-access-policy --cluster-name "$NAME" --principal-arn "$me" --access-scope type=cluster \
  --policy-arn arn:aws:eks::aws:cluster-access-policy/AmazonEKSClusterAdminPolicy >/dev/null
aws eks update-kubeconfig --name "$NAME" >/dev/null
for try in {1..12}; do # a new entry needs some seconds
  kubectl get namespaces >/dev/null 2>&1 && break
  [[ $try == 12 ]] && fail "The cluster does not let you in."
  sleep 5
done
kubectl get namespace "$NAME" >/dev/null 2>&1 || kubectl create namespace "$NAME" >/dev/null

echo "== the GitHub app (https://github.com/settings/developers)"
read -rp "Client ID: " id
read -rsp "Client secret (not shown): " secret
echo
[[ $id =~ ^[A-Za-z0-9._-]+$ && $secret =~ ^[A-Za-z0-9._-]+$ ]] || fail "These two look wrong."

# as_secret NAME SETTING VALUE SETTING VALUE ...: printf is a part of the shell, so it has no arguments
# that others could see.
as_secret() {
  printf '%s\n' "$@" | jq --raw-input --null-input '[inputs] as $in | {
    apiVersion: "v1", kind: "Secret", metadata: {name: $in[0]},
    stringData: ([range(1; $in | length; 2) as $at | {("LLM_GATEWAY_" + $in[$at]): $in[$at + 1]}] | add)}'
}
send() {
  # "--server-side", because otherwise kubectl keeps a second copy in a note at the Secret
  as_secret "$@" | kubectl apply --server-side --namespace "$NAME" --filename -
}

if [[ -n $(kubectl get secret llm-gateway-gateway --namespace "$NAME" --ignore-not-found --output name) ]]; then
  as_secret llm-gateway-control GITHUB_CLIENT_ID "$id" GITHUB_CLIENT_SECRET "$secret" |
    kubectl patch secret llm-gateway-control --namespace "$NAME" --patch-file /dev/stdin
  echo "Only the GitHub values are new. The control API reads them when it starts again:"
  echo "  kubectl --namespace $NAME rollout restart deployment/control"
  exit
fi

echo "== key pair, locked by KMS"
key=$(aws kms describe-key --key-id "alias/$NAME" --query KeyMetadata.Arn --output text)
pair=$(openssl genpkey -algorithm X25519)
# The last 32 bytes of this format are the key itself.
private=$(printf '%s\n' "$pair" | openssl pkey -outform DER | tail -c 32 | base64 -w 0)
public=$(printf '%s\n' "$pair" | openssl pkey -pubout -outform DER | tail -c 32 | base64 -w 0)
# The context is the same as in backend/gateway/kms.py.
locked=$(printf '%s' "$private" | aws kms encrypt --key-id "$key" --plaintext fileb:///dev/stdin \
  --encryption-context purpose=llm-gateway-decryption-key --query CiphertextBlob --output text)
unset pair private

echo "== database"
read -r host master < <(aws rds describe-db-instances --db-instance-identifier "$NAME" --output text \
  --query 'DBInstances[0].[Endpoint.Address,MasterUserSecret.SecretArn]')
[[ -n ${master:-} ]] || fail "The database is not ready."
owner=$(aws secretsmanager get-secret-value --secret-id "$master" --query SecretString --output text |
  jq --raw-output '(.username | @uri) + ":" + (.password | @uri)')
app="llm_gateway_app:$(openssl rand -hex 32)"
address="@$host:5432/llm_gateway?sslmode=require"

echo "== sending"
send llm-gateway-owner DATABASE_URL "postgresql://$owner$address" APP_DATABASE_URL "postgresql://$app$address"
send llm-gateway-control DATABASE_URL "postgresql://$app$address" ENCRYPTION_KEY "public-$public" \
  GITHUB_CLIENT_ID "$id" GITHUB_CLIENT_SECRET "$secret"
# Last, because it says that all three are there.
send llm-gateway-gateway DATABASE_URL "postgresql://$app$address" LOCKED_DECRYPTION_KEY "$locked" KMS_KEY "$key"

echo "Done. Now approve the second half of the workflow on GitHub."
