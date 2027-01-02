#!/usr/bin/env bash
# Does the image that GitHub built and signed for a commit really start under the chart's own rule,
# and is the same program without that signature refused? About a minute.
#
#   ./experiments/cluster/signed.sh COMMIT
#
# It installs the product a second time in the test cluster, in the namespace "signed", with the same
# database. Nobody may make a call there: this image knows only the real providers.
set -euo pipefail
cd "$(dirname "$0")/../.."
export KUBECONFIG="$HOME/.kube/kind-llm-gateway"
COMMIT=$(git rev-parse "$1")
IMAGE=ghcr.io/gokul-pv/llm-gateway
WORKFLOW=https://github.com/gokul-pv/llm-gateway/.github/workflows/release.yml@refs/heads/main

digest=$(docker buildx imagetools inspect "$IMAGE:$COMMIT" --format '{{json .Manifest}}' |
  python3 -c 'import json, sys; print(json.load(sys.stdin)["digest"])')
echo "image of $COMMIT: $digest"
cosign verify "$IMAGE@$digest" --certificate-identity "$WORKFLOW" \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com --output json 2>/dev/null |
  python3 -c 'import json, sys; print("signatures by our own workflow:", len(json.load(sys.stdin)))'

kubectl create namespace signed --dry-run=client --output yaml | kubectl apply --filename - >/dev/null
trap 'kubectl delete namespace signed --wait=false >/dev/null' EXIT
for name in owner control gateway; do # copies them inside the cluster, and prints nothing
  kubectl --namespace llm-gateway get secret "llm-gateway-$name" --output json |
    python3 -c 'import json, sys
s = json.load(sys.stdin)
s["metadata"] = {"name": s["metadata"]["name"], "namespace": "signed"}
print(json.dumps(s))' | kubectl apply --filename - >/dev/null
done

install() { # REPOSITORY DIGEST
  helm upgrade --install signed deploy/chart --namespace signed --values deploy/chart/values-kind.yaml \
    --set "image.repository=$1,image.tag=$COMMIT,image.digest=$2,signedImages.alsoAllowed=null" \
    --set gateway.app=backend.gateway.app:app,control.app=backend.control.app:app \
    --set gateway.env=null,control.env=null,monitoring.enabled=false,gateway.copies=1,gateway.mostCopies=1 \
    --set service.type=ClusterIP,service.gatewayNodePort=null,service.controlNodePort=null "${@:3}"
}
began=$(date +%s)
install "$IMAGE" "$digest" --timeout 4m >/dev/null
kubectl --namespace signed rollout status deployment/control --timeout 2m >/dev/null
kubectl --namespace signed wait rollout/gateway --for jsonpath='{.status.availableReplicas}'=1 --timeout 2m >/dev/null
echo "the signed image runs after $(($(date +%s) - began)) seconds:"
kubectl --namespace signed get pods --output custom-columns='POD:.metadata.name,STATE:.status.phase,IMAGE:.status.containerStatuses[0].imageID'
kubectl --namespace signed exec deployment/control -- /usr/local/bin/python3.13 -c '
import urllib.request
print("its control API says:", urllib.request.urlopen("http://127.0.0.1:8001/health").read().decode())'
gateway=$(kubectl --namespace signed get pods --selector app.kubernetes.io/component=gateway --output name)
kubectl --namespace signed exec "$gateway" -- /usr/local/bin/python3.13 -c '
import urllib.request
print("its gateway says:", urllib.request.urlopen("http://127.0.0.1:8002/health").read().decode())'

refused() { # NAME IMAGE: really tries to start it, no dry run
  if answer=$(kubectl --namespace signed run "$1" --image "$2" --restart Never 2>&1); then
    echo "  FAILED: $2 was accepted"
    return 1
  fi
  grep -q 'only-our-signed-images' <<<"$answer" || { echo "  FAILED for another reason: $answer"; return 1; }
  echo "  refused: $2"
}
echo "what nobody signed, in the same namespace:"
refused local docker.io/library/llm-gateway-pretend:dev
refused base gcr.io/distroless/cc-debian13:nonroot
refused other ghcr.io/aquasecurity/trivy:0.77.0
