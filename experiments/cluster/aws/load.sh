#!/usr/bin/env bash
# The load and failure tests of experiments/cluster, on AWS. Run in AWS CloudShell, after the deploy workflow:
#
#   ./experiments/cluster/aws/load.sh up             one more machine ($0.21 an hour) and a second gateway
#   ./experiments/cluster/aws/load.sh test load delay       also: load steps, load one-key, load streams,
#                                                           failures kill, stop, provider, later; scaling
#   ./experiments/cluster/aws/load.sh test failures failover    Postgres moves to its standby. 5 minutes
#   ./experiments/cluster/aws/load.sh test failures machine     a machine with a gateway is gone. 5 minutes
#   ./experiments/cluster/aws/load.sh results        puts the raw results into load-results.tar.gz
#   ./experiments/cluster/aws/load.sh down           removes all of it, also the machine
#
# The second gateway is the signed image of the product from the product's chart, in the namespace
# "load-test", with a database, a database user and a key pair of its own on the same servers. It alone
# sends its calls to a pretend provider, see kustomization.yaml. The product itself is not touched.
#
# Terraform does not know the machine. If "down" is forgotten, "Remove from AWS" removes it too.
set -euo pipefail
set +x # never print what runs
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
WHERE=$PWD
cd "$ROOT"

export AWS_REGION=eu-central-1 AWS_PAGER=""
NAME=llm-gateway # of the cluster, the database, the machines and the namespace of the product
GROUP=$NAME-load
SPACE=load-test LAB=load-lab # the gateway; the load maker and the pretend provider
MACHINE=c7i.xlarge # 4 processors that are always ours, unlike those of a t3. $0.2037 an hour
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
export KUBECONFIG="$WORK/kubeconfig"

fail() {
  echo "$*" >&2
  exit 1
}
in_lab() { kubectl --namespace "$LAB" exec deployment/lab --container "$@"; }

more_machines() {
  if aws eks describe-nodegroup --cluster-name "$NAME" --nodegroup-name "$GROUP" >/dev/null 2>&1; then
    return
  fi
  # Like the machines of Terraform, but of another kind, and closed to everything that does not ask for it.
  aws eks describe-nodegroup --cluster-name "$NAME" --nodegroup-name "$NAME" --output json |
    jq --arg name "$GROUP" --arg kind "$MACHINE" '.nodegroup | {
      clusterName, nodegroupName: $name, nodeRole, subnets: .subnets[:1], instanceTypes: [$kind],
      scalingConfig: {minSize: 1, maxSize: 1, desiredSize: 1},
      launchTemplate: {id: .launchTemplate.id, version: .launchTemplate.version},
      labels: {purpose: "load"}, taints: [{key: "purpose", value: "load", effect: "NO_SCHEDULE"}],
      tags: {Project: "llm-gateway"}}' |
    aws eks create-nodegroup --cli-input-json file:///dev/stdin >/dev/null
}

as_secret() { # NAME SETTING VALUE ...: see deploy/aws/send-secrets.sh
  printf '%s\n' "$@" | jq --raw-input --null-input '[inputs] as $in | {
    apiVersion: "v1", kind: "Secret", metadata: {name: $in[0]},
    stringData: ([range(1; $in | length; 2) as $at | {("LLM_GATEWAY_" + $in[$at]): $in[$at + 1]}] | add)}'
}
send() { # NAMESPACE NAME SETTING VALUE ...
  as_secret "${@:2}" | kubectl apply --server-side --namespace "$1" --filename - >/dev/null
}
secrets() {
  local administrator password place owner app pair private public
  [[ -z $(kubectl --namespace "$SPACE" get secret llm-gateway-gateway --ignore-not-found --output name) ]] || return 0
  administrator=$(kubectl --namespace "$NAME" get secret llm-gateway-owner --output json |
    jq --raw-output '.data.LLM_GATEWAY_DATABASE_URL | @base64d')
  place=${administrator##*@}
  [[ $place == */llm_gateway* ]] || fail "The address of the database looks wrong."
  password=$(openssl rand -hex 32)
  # The administrator's password stays in the namespace of the product.
  printf '%s\n' "$administrator" "$password" |
    kubectl --namespace "$NAME" exec --stdin deployment/control -- /usr/local/bin/python3.13 -c "$(<"$HERE/database.py")"
  place=${place/\/llm_gateway//load_test}
  owner="postgresql://load_test_owner:$password@$place"
  app="postgresql://load_test_app:$(openssl rand -hex 32)@$place"
  pair=$(openssl genpkey -algorithm X25519)
  private=$(printf '%s\n' "$pair" | openssl pkey -outform DER | tail -c 32 | base64 -w 0)
  public=$(printf '%s\n' "$pair" | openssl pkey -pubout -outform DER | tail -c 32 | base64 -w 0)
  send "$LAB" llm-gateway-owner DATABASE_URL "$owner"
  send "$SPACE" llm-gateway-owner DATABASE_URL "$owner" APP_DATABASE_URL "$app"
  send "$SPACE" llm-gateway-control DATABASE_URL "$app" ENCRYPTION_KEY "public-$public" \
    GITHUB_CLIENT_ID unused GITHUB_CLIENT_SECRET unused
  send "$SPACE" llm-gateway-gateway DATABASE_URL "$app" DECRYPTION_KEY "$private" # last: all are there
}

chart() { # MORE ARGUMENTS
  helm template load-test deploy/chart --namespace "$SPACE" --values "$WORK/product.json" --values "$HERE/values.yaml" "$@"
}

up() {
  local commit
  commit=$(git rev-parse HEAD)
  command -v helm >/dev/null || deploy/aws/tools.sh "$WORK/tools"
  export PATH="$PATH:$WORK/tools"

  echo "== one more machine, for the load maker and the pretend provider"
  more_machines
  echo "== a database of its own"
  for space in "$SPACE" "$LAB"; do
    kubectl create namespace "$space" --dry-run=client --output yaml | kubectl apply --filename -
  done
  secrets
  aws eks wait nodegroup-active --cluster-name "$NAME" --nodegroup-name "$GROUP"
  sed "s/COMMIT/$commit/" "$HERE/lab.yaml" | kubectl apply --filename - >/dev/null
  kubectl --namespace "$LAB" rollout status deployment/lab --timeout 8m

  echo "== a second gateway"
  # The same version, and the same way to the database, as the product has.
  helm get values "$NAME" --namespace "$NAME" --all --output json |
    jq '{image: (.image | {repository, tag, digest}), databaseEgress}' >"$WORK/product.json"
  kubectl create configmap pretend-gateway --from-file backend/tests/pretend_gateway.py --dry-run=client --output yaml |
    kubectl --namespace "$SPACE" apply --filename -
  kubectl --namespace "$SPACE" delete job migrate --ignore-not-found
  # Who may speak to whom, and the check of the signature, before the first program.
  chart --show-only templates/network.yaml --show-only templates/signed-images.yaml \
    --show-only templates/migrate.yaml | kubectl --namespace "$SPACE" apply --filename - >/dev/null
  kubectl --namespace "$SPACE" wait job/migrate --for condition=Complete --timeout 5m
  chart >"$WORK/chart.yaml"
  cp "$HERE/kustomization.yaml" "$WORK/"
  kubectl kustomize "$WORK" | kubectl --namespace "$SPACE" apply --filename - >/dev/null
  kubectl --namespace "$SPACE" wait rollout/gateway --for jsonpath='{.status.phase}'=Healthy --timeout 6m
  # It is healthy with the first copy already. The autoscaler makes the other three.
  kubectl --namespace "$SPACE" wait rollout/gateway --for jsonpath='{.status.availableReplicas}'=4 --timeout 5m
  kubectl --namespace "$SPACE" get pods --output wide
  in_lab maker -- python -c "from experiments.cluster.lab import prepare; prepare()"
  echo "Ready. It costs \$0.21 an hour more, until \"down\"."
}

# The load maker says when and what. Only this shell, with the owner's sign-in, can do it.
break_it() { # failover | machine NODE
  local id
  case $1 in
    failover)
      aws rds reboot-db-instance --db-instance-identifier "$NAME" --force-failover --output text \
        --query DBInstance.DBInstanceStatus ;;
    machine)
      id=$(kubectl get node "$2" --output jsonpath='{.spec.providerID}')
      # Without the option the machine first stops its programs in good order, which is not what we test.
      aws ec2 terminate-instances --instance-ids "${id##*/}" --skip-os-shutdown --output text \
        --query 'TerminatingInstances[].CurrentState.Name' ;;
  esac
}
run_test() {
  local line word
  [[ $# -gt 0 ]] || fail "Which one? See the start of this file."
  [[ $1 == load || $1 == failures || $1 == scaling ]] || fail "This test does not fit AWS: $1"
  in_lab maker -- python -u -m "experiments.cluster.$1" "${@:2}" | while read -r line; do
    printf '%s\n' "$line"
    [[ $line == "BREAK "* ]] || continue
    read -ra word <<<"$line"
    break_it "${word[@]:1}" </dev/null || echo "COULD NOT BREAK IT. This run says nothing." >&2
  done
  if [[ "$*" == "failures failover" ]]; then
    aws rds describe-events --source-type db-instance --source-identifier "$NAME" --duration 30 \
      --output text --query 'Events[].[Date,Message]'
  fi
}

down() {
  echo "== the second gateway, the load maker and the machine"
  kubectl delete namespace "$SPACE" "$LAB" --ignore-not-found --wait=false
  if aws eks describe-nodegroup --cluster-name "$NAME" --nodegroup-name "$GROUP" >/dev/null 2>&1; then
    aws eks delete-nodegroup --cluster-name "$NAME" --nodegroup-name "$GROUP" >/dev/null
    aws eks wait nodegroup-deleted --cluster-name "$NAME" --nodegroup-name "$GROUP" ||
      fail "THE MACHINE IS STILL THERE AND COSTS MONEY. Run this again, or \"Remove from AWS\"."
  fi
  echo "Gone. The database load_test stays until the whole server goes."
}

aws eks update-kubeconfig --name "$NAME" >/dev/null
case ${1:-} in
  up) up ;;
  test) run_test "${@:2}" ;;
  results)
    in_lab maker -- tar -cz -C experiments/cluster/results aws >"$WHERE/load-results.tar.gz"
    echo "Now: Actions > Download file > $WHERE/load-results.tar.gz" ;;
  down) down ;;
  *) fail "up, test, results or down? See the start of this file." ;;
esac
