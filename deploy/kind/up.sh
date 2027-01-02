#!/usr/bin/env bash
# From nothing to a first streamed answer: "make cluster". Needs the tools of deploy/tools.sh.
# Run it again to build and install a changed version in the same cluster.
set -euo pipefail
cd "$(dirname "$0")/../.."

CLUSTER=llm-gateway
export KUBECONFIG="$HOME/.kube/kind-$CLUSTER" # a file of its own, so no other cluster can be hit
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

ROLLOUTS=1.11.0 METRICS=0.9.1 KYVERNO=3.10.0

# fetch CHECKSUM ADDRESS: the checksum is the one that the publisher shows for this file
fetch() {
  curl --fail --silent --show-error --location --proto '=https' --retry 3 -o "$WORK/${2##*/}" "$2"
  echo "$1  $WORK/${2##*/}" | sha256sum --check --quiet
}

echo "== images"
docker build --quiet --file deploy/Dockerfile --target product --tag llm-gateway:dev .
docker build --quiet --file deploy/Dockerfile --target pretend --tag llm-gateway-pretend:dev .
# The name of a version follows its content, so a changed program is a new version for the cluster.
TAG=dev-$(docker image inspect --format '{{.Id}}' llm-gateway-pretend:dev | cut -c8-19)
docker tag llm-gateway-pretend:dev "llm-gateway-pretend:$TAG"

if ! kind get clusters 2>/dev/null | grep -x "$CLUSTER" >/dev/null; then
  echo "== cluster"
  kind create cluster --name "$CLUSTER" --config deploy/kind/cluster.yaml --kubeconfig "$KUBECONFIG" --wait 120s
fi
kind load docker-image llm-gateway-pretend:dev "llm-gateway-pretend:$TAG" --name "$CLUSTER"

echo "== parts that every cluster needs"
for name in argo-rollouts postgres pretend llm-gateway; do
  kubectl create namespace "$name" --dry-run=client --output yaml | kubectl apply --filename -
done
fetch 8ba1b15e22b4d1a38b12893af295fa803a925ac456aac8dda97f7149fdddcffc \
  "https://github.com/argoproj/argo-rollouts/releases/download/v$ROLLOUTS/install.yaml"
kubectl apply --server-side --namespace argo-rollouts --filename "$WORK/install.yaml" >/dev/null
fetch 3c7f57cdbee0f57fb0259a150e8f6d6cb4f29d72d1aa5dce8803151dd6d4c2a1 \
  "https://github.com/kubernetes-sigs/metrics-server/releases/download/v$METRICS/components.yaml"
# The machine of a kind cluster has a certificate that nobody signed. Only here is that accepted.
sed -i 's/^\( *\)- --kubelet-use-node-status-port$/&\n\1- --kubelet-insecure-tls/' "$WORK/components.yaml"
kubectl apply --filename "$WORK/components.yaml" >/dev/null
fetch 55961392dc0821eb367323f0e9585c061dd4407ef7ada921bd56ea1642c2a301 \
  "https://kyverno.github.io/kyverno/kyverno-$KYVERNO.tgz"
helm upgrade --install kyverno "$WORK/kyverno-$KYVERNO.tgz" --namespace kyverno --create-namespace \
  --values deploy/kind/kyverno.yaml --wait --timeout 5m >/dev/null

echo "== database, pretend providers and pretend GitHub"
if ! kubectl --namespace postgres get secret postgres >/dev/null 2>&1; then
  PYTHONPATH=. uv run --quiet python deploy/kind/make_secrets.py | kubectl create --filename -
fi
kubectl apply --filename deploy/kind/services.yaml >/dev/null
kubectl --namespace postgres rollout status deployment/postgres --timeout 3m
kubectl --namespace pretend rollout status deployment/provider --timeout 2m
kubectl --namespace pretend rollout status deployment/github --timeout 2m
kubectl --namespace argo-rollouts rollout status deployment/argo-rollouts --timeout 3m

echo "== our programs"
helm upgrade --install llm-gateway deploy/chart --namespace llm-gateway \
  --values deploy/chart/values-kind.yaml --set "image.tag=$TAG" --timeout 5m "$@"
kubectl --namespace llm-gateway rollout status deployment/control --timeout 3m
kubectl --namespace llm-gateway wait rollout/gateway --for jsonpath='{.status.availableReplicas}'=4 --timeout 4m
kubectl --namespace llm-gateway get pods

echo "== first call"
uv run --quiet python deploy/kind/first_call.py
echo
echo "The page: http://127.0.0.1:8001  The gateway: http://127.0.0.1:8002"
echo "Look inside: export KUBECONFIG=$KUBECONFIG    Remove everything: make cluster-down"
