#!/usr/bin/env bash
# The second half of the deploy workflow: everything inside the cluster.
#
#   deploy/aws/install.sh VERSION sha256:DIGEST
#
# Needs an AWS identity, the outputs of Terraform and the Secrets of send-secrets.sh. Run it again for a
# new version.
set -euo pipefail
cd "$(dirname "$0")/../.."

VERSION=$1 DIGEST=$2
[[ $DIGEST =~ ^sha256:[0-9a-f]{64}$ ]] || { echo "The digest must look like sha256:..." >&2; exit 1; }
# The first three as in deploy/kind/up.sh
ROLLOUTS=1.11.0 METRICS=0.9.1 KYVERNO=3.10.0 BALANCER=3.8.0
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
export KUBECONFIG="$WORK/kubeconfig" AWS_REGION=eu-central-1

fetch() { # CHECKSUM ADDRESS
  curl --fail --silent --show-error --location --proto '=https' --retry 3 --output "$WORK/${2##*/}" "$2"
  echo "$1  $WORK/${2##*/}" | sha256sum --check --quiet
}

terraform -chdir=deploy/terraform output -raw chart_values >"$WORK/values.yaml"
vpc=$(terraform -chdir=deploy/terraform output -raw vpc)
aws eks update-kubeconfig --name llm-gateway >/dev/null

for name in llm-gateway-owner llm-gateway-control llm-gateway-gateway; do
  kubectl --namespace llm-gateway get secret "$name" --output name ||
    { echo "Run deploy/aws/send-secrets.sh in CloudShell first, then run this job again." >&2; exit 1; }
done

echo "== parts that every cluster needs"
for name in argo-rollouts monitoring; do
  kubectl create namespace "$name" --dry-run=client --output yaml | kubectl apply --filename -
done
fetch 8ba1b15e22b4d1a38b12893af295fa803a925ac456aac8dda97f7149fdddcffc \
  "https://github.com/argoproj/argo-rollouts/releases/download/v$ROLLOUTS/install.yaml"
kubectl apply --server-side --namespace argo-rollouts --filename "$WORK/install.yaml" >/dev/null
fetch 3c7f57cdbee0f57fb0259a150e8f6d6cb4f29d72d1aa5dce8803151dd6d4c2a1 \
  "https://github.com/kubernetes-sigs/metrics-server/releases/download/v$METRICS/components.yaml"
kubectl apply --filename "$WORK/components.yaml" >/dev/null
fetch 55961392dc0821eb367323f0e9585c061dd4407ef7ada921bd56ea1642c2a301 \
  "https://kyverno.github.io/kyverno/kyverno-$KYVERNO.tgz"
# Three copies: without an answer from Kyverno no pod of ours starts, also after a machine is lost.
helm upgrade --install kyverno "$WORK/kyverno-$KYVERNO.tgz" --namespace kyverno --create-namespace \
  --values deploy/kind/kyverno.yaml --set admissionController.replicas=3 --wait --timeout 5m >/dev/null
fetch a221ea52eecf64f9a9006b608c029fc8c263c2a289af035d267a9c57a116aa79 \
  "https://aws.github.io/eks-charts/aws-load-balancer-controller-$BALANCER.tgz"
# It only fills the target groups that Terraform made. It must make nothing at AWS by itself, because
# "terraform destroy" would not know about it.
helm upgrade --install aws-load-balancer-controller "$WORK/aws-load-balancer-controller-$BALANCER.tgz" \
  --namespace kube-system --set serviceAccount.name=aws-load-balancer-controller \
  --set clusterName=llm-gateway --set region="$AWS_REGION" --set vpcId="$vpc" \
  --set createIngressClassResource=false --set enableServiceMutatorWebhook=false \
  --set enableShield=false --set enableWaf=false --set enableWafv2=false --wait --timeout 5m >/dev/null
# A new pod counts as ready only when the load balancer can reach it, so an update waits for that.
kubectl label namespace llm-gateway elbv2.k8s.aws/pod-readiness-gate-inject=enabled --overwrite
kubectl --namespace argo-rollouts rollout status deployment/argo-rollouts --timeout 3m

echo "== our programs"
helm upgrade --install llm-gateway deploy/chart --namespace llm-gateway \
  --values deploy/chart/values-aws.yaml --values "$WORK/values.yaml" \
  --set-string "image.tag=$VERSION" --set-string "image.digest=$DIGEST" --timeout 10m
kubectl --namespace llm-gateway rollout status deployment/control --timeout 5m
# Until the controller has seen the change, "Healthy" is still about the old version.
kubectl --namespace llm-gateway wait rollout/gateway --timeout 2m --for \
  jsonpath='{.status.observedGeneration}'="$(kubectl --namespace llm-gateway get rollout gateway \
    --output jsonpath='{.metadata.generation}')"
# An update goes step by step and checks itself, so it takes longer than the first installation.
kubectl --namespace llm-gateway wait rollout/gateway --for jsonpath='{.status.phase}'=Healthy --timeout 25m

url=$(terraform -chdir=deploy/terraform output -raw gateway_url)
curl --fail --silent --show-error --retry 20 --retry-delay 15 --retry-all-errors "$url/health"
