#!/usr/bin/env bash
# Tries two updates of the gateway in the running test cluster while calls arrive: "make cluster-update".
#   1. a good version, which must replace all copies without a failed call
#   2. one with a wrong decryption key, which must go away again by itself
# Needs monitoring in that cluster, because Prometheus judges the new version. About 6 minutes.
set -euo pipefail
cd "$(dirname "$0")/../.."
export KUBECONFIG="$HOME/.kube/kind-llm-gateway"
CALLS=$(mktemp)
sender=""
trap '[[ -z $sender ]] || kill "$sender" 2>/dev/null || true; rm -f "$CALLS"' EXIT

rollout() { kubectl --namespace llm-gateway get rollout gateway --output jsonpath="{$1}"; }
fail() {
  echo "FAILED  $*" >&2
  exit 1
}
update() { # helm's arguments: what differs
  helm upgrade llm-gateway deploy/chart --namespace llm-gateway --reuse-values "$@" >/dev/null
  until [[ $(rollout .status.observedGeneration) == $(rollout .metadata.generation) ]]; do sleep 1; done
}
start_calls() {
  PYTHONPATH=. uv run --quiet python -m deploy.kind.calls >"$CALLS" &
  sender=$!
  until grep -q ready "$CALLS"; do
    kill -0 "$sender" || fail "no calls can be sent"
    sleep 1
  done
}
stop_calls() { # leaves what it found in "result"
  pkill -TERM --parent "$sender" || true # "uv" starts Python as its child
  wait "$sender" || true
  sender=""
  result=$(grep "calls:" "$CALLS") || fail "the calls ended without a result"
  echo "  $result"
}
wait_for() { # PHASE: shows each step on the way
  local said="" now phase
  for _ in {1..400}; do
    phase=$(rollout .status.phase)
    now="$phase, step $(rollout .status.currentStepIndex) of 4, $(rollout .status.updatedReplicas) new copies"
    [[ $now == "$said" ]] || echo "  $(date +%T)  $now"
    said=$now
    [[ $phase != "$1" ]] || return 0
    sleep 1
  done
  return 1
}

[[ $(rollout .status.phase) == Healthy ]] || fail "an update is still running, or waits for a person"

echo "== a good version"
start_calls
update --set-string "gateway.env.UPDATE=$(date +%s)"
wait_for Healthy || fail "the good version did not get through"
good=$(rollout .status.stableRS)
[[ $good == "$(rollout .status.currentPodHash)" ]] || fail "the old version is still the one in use"
stop_calls
[[ $result =~ ^calls:\ [0-9]+\ answered$ ]] || fail "calls were lost"

echo "== a version with a wrong decryption key"
start_calls
wrong=$(PYTHONPATH=. uv run --quiet python -c 'from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey as K
from backend.shared.keys import private_key_text as text
print(text(K.generate()))')
update --set-string "gateway.env.LLM_GATEWAY_DECRYPTION_KEY=$wrong"
wait_for Degraded || fail "the bad version was not stopped"
[[ $(rollout .status.stableRS) == "$good" ]] || fail "the bad version is the one in use"
kubectl --namespace llm-gateway wait rollout/gateway --for jsonpath='{.status.availableReplicas}'=4 --timeout 2m >/dev/null
stop_calls
echo "  $(rollout .status.message)"
helm rollback llm-gateway --namespace llm-gateway >/dev/null # so that the chart says the same as the cluster
wait_for Healthy || fail "the good version did not come back"
echo "== both as wanted"
