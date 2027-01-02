#!/usr/bin/env bash
# Tries, in the running test cluster, what the chart must refuse: "make cluster-check".
set -euo pipefail
cd "$(dirname "$0")/../.."
export KUBECONFIG="$HOME/.kube/kind-llm-gateway"
# Signed by a workflow of GitHub in the same way as ours, but by another project.
THEIR_IMAGE=ghcr.io/aquasecurity/trivy:0.77.0
THEIR_WORKFLOW=https://github.com/aquasecurity/trivy/.github/workflows/reusable-release.yaml@refs/tags/v0.77.0
UNSIGNED_IMAGE=postgres:18.7-bookworm

failed=0
expect() { # expect WANTED FOUND WHAT
  if [[ $2 == "$1" ]]; then echo "  ok      $3: $2"; else echo "  FAILED  $3: $2, wanted $1"; failed=1; fi
}

# There is no shell in the image, but Python can open a connection.
connect='import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), 3).close()
    print("open")
except OSError as problem:
    print("closed")'
from() { # from NAMESPACE TARGET ADDRESS PORT
  kubectl --namespace "$1" exec "$2" -- /usr/local/bin/python3.13 -c "$connect" "$3" "$4"
}

node=$(kubectl get nodes --output jsonpath='{.items[0].status.addresses[0].address}')
gateway=$(kubectl --namespace llm-gateway get pods --output jsonpath='{.items[0].metadata.name}' \
  --selector app.kubernetes.io/component=gateway --field-selector status.phase=Running)
targets=(
  "169.254.169.254 80 the cloud's own address for passwords"
  "kubernetes.default 443 the Kubernetes API"
  "$node 10250 the machine itself"
  "control.llm-gateway 8001 the control API"
)
echo "From a pod without our rules, to see that something answers there"
for target in "${targets[@]}"; do
  read -r address port what <<<"$target"
  echo "  $what: $(from pretend deployment/provider "$address" "$port")" # the cloud's one only on a cloud machine
done
echo "From inside a gateway copy"
for target in "${targets[@]}"; do
  read -r address port what <<<"$target"
  expect closed "$(from llm-gateway "$gateway" "$address" "$port")" "$what"
done
expect open "$(from llm-gateway "$gateway" postgres.postgres 5432)" "the database"
expect open "$(from llm-gateway "$gateway" example.com 443)" "the internet, where the providers are"
expect closed "$(from llm-gateway "$gateway" example.com 80)" "the internet without encryption"

echo "Images, tried without starting anything"
start() { # start NAMESPACE IMAGE
  if output=$(kubectl --namespace "$1" run try --image "$2" --dry-run=server 2>&1); then echo accepted
  elif grep -qE 'not signed by|no signatures found|only-our-signed-images' <<<"$output"; then echo refused
  else echo "unexpected: $output"; fi
}
expect refused "$(start llm-gateway "$UNSIGNED_IMAGE")" "an image without our signature"
expect refused "$(start llm-gateway "$THEIR_IMAGE")" "an image that another project signed"
expect accepted "$(start llm-gateway docker.io/library/llm-gateway-pretend:dev)" "the local image that values-kind.yaml allows"

# The same rule with another workflow's name must accept that project's image. So a refusal above
# comes from the wrong signature, and not from a rule that refuses everything.
kubectl create namespace try-signature --dry-run=client --output yaml | kubectl apply --filename - >/dev/null
trap 'kubectl delete namespace try-signature --wait=false >/dev/null' EXIT
helm template try deploy/chart --values deploy/chart/values-kind.yaml --show-only templates/signed-images.yaml \
  --set "signedImages.workflow=$THEIR_WORKFLOW" |
  kubectl --namespace try-signature apply --filename - >/dev/null
for _ in $(seq 20); do # until the rule is active, everything is accepted
  [[ $(start try-signature "$UNSIGNED_IMAGE") == refused ]] && break
  sleep 1
done
expect refused "$(start try-signature "$UNSIGNED_IMAGE")" "with their name in the rule: an unsigned image"
expect accepted "$(start try-signature "$THEIR_IMAGE")" "with their name in the rule: their signed image"

echo "The chart without monitoring and without more settings, tried without starting anything"
if output=$(helm template try deploy/chart --set image.tag=try,image.digest=sha256:try,monitoring.enabled=false \
  --set control.publicUrl=https://try.example,control.gatewayUrl=https://try.example --show-only templates/gateway.yaml |
  kubectl --namespace try-signature apply --server-side --dry-run=server --filename - 2>&1); then found=accepted; else found=$output; fi
expect accepted "$found" "the gateway"

echo "Inside the container"
if kubectl --namespace llm-gateway exec "$gateway" -- sh -c true 2>/dev/null; then shell=yes; else shell=no; fi
expect no "$shell" "a shell"
expect 65532 "$(kubectl --namespace llm-gateway exec "$gateway" -- /usr/local/bin/python3.13 -c 'import os; print(os.getuid())')" "the user (0 is root)"
expect refused "$(kubectl --namespace llm-gateway exec "$gateway" -- /usr/local/bin/python3.13 -c '
try:
    open("/app/planted", "w")
    print("written")
except OSError:
    print("refused")')" "writing a file"
exit "$failed"
