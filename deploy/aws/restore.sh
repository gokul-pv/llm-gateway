#!/usr/bin/env bash
# Restores the automated backup of the database to a second, private one, proves that the data is
# right, writes down how long it took, and removes the second one again. Run in AWS CloudShell, after
# the deploy workflow and some calls, while nobody uses the server:
#
#   ./deploy/aws/restore.sh
#
# The proof: a fingerprint of every row and the sums of the spending records, taken BEFORE the moment
# that is restored, must be the same in the copy. See deploy/aws/books.py.
#
# CloudShell ends after 20 to 30 minutes without a key press, also while this runs. If that happens, run
# it again: it first removes the copy of the last run. "Remove from AWS" removes it too.
set -euo pipefail
cd "$(dirname "$0")"

export AWS_REGION=eu-central-1 AWS_PAGER=""
NAME=llm-gateway # of the cluster, the database, its network and the namespace
COPY=$NAME-restored
WORK=$(mktemp -d)
export KUBECONFIG="$WORK/kubeconfig"
pods=0

fail() {
  echo "$*" >&2
  exit 1
}

# A filter, because asking for a database that is gone would be an error like any other.
state() {
  aws rds describe-db-instances --filters "Name=db-instance-id,Values=$COPY" --output text \
    --query 'DBInstances[].DBInstanceStatus'
}

remove_copy() {
  local now try
  for try in {1..120}; do # AWS refuses while it still makes the copy
    now=$(state) || now=unknown
    [[ -n $now ]] || return 0
    [[ $now == deleting || $now == unknown ]] ||
      aws rds delete-db-instance --db-instance-identifier "$COPY" --skip-final-snapshot \
        --delete-automated-backups --output text --query DBInstance.DBInstanceStatus 2>"$WORK/refused" || true
    ((try % 10)) || echo "   still there: $now"
    sleep 15
  done
  cat "$WORK/refused" >&2 2>/dev/null || true
  return 1
}

finish() {
  local code=$?
  trap '' INT TERM HUP
  kubectl --namespace "$NAME" delete pod --selector made-by=restore --ignore-not-found --wait=false >/dev/null 2>&1 || true
  if [[ -n ${asked:-} ]]; then
    echo "== removing the copy"
    if remove_copy; then
      echo "The copy is gone."
    else
      code=1
      echo "THE COPY IS STILL THERE AND COSTS MONEY. Remove it by hand:" >&2
      echo "  aws rds delete-db-instance --db-instance-identifier $COPY --skip-final-snapshot --delete-automated-backups" >&2
    fi
  fi
  rm -rf "$WORK"
  exit "$code"
}
trap finish EXIT
trap 'exit 130' INT TERM HUP

# books FILE [HOST]: runs books.py in the cluster, because the databases have no public address. As a
# pod of the migration it may reach the database and nothing else, and it needs our signed image.
books() {
  local pod phase
  pods=$((pods + 1))
  pod=books-$pods-$$
  jq --null-input --rawfile program books.py --arg name "$pod" --arg image "$image" --arg host "${2:-}" '{
    apiVersion: "v1", kind: "Pod",
    metadata: {name: $name, labels: {"made-by": "restore",
      "app.kubernetes.io/name": "llm-gateway", "app.kubernetes.io/component": "migrate"}},
    spec: {
      restartPolicy: "Never", automountServiceAccountToken: false, enableServiceLinks: false,
      securityContext: {runAsNonRoot: true, runAsUser: 65532, runAsGroup: 65532,
        seccompProfile: {type: "RuntimeDefault"}},
      containers: [{name: "books", image: $image, command: ["/usr/local/bin/python3.13", "-c", $program, $host],
        envFrom: [{secretRef: {name: "llm-gateway-owner"}}],
        resources: {requests: {cpu: "50m", memory: "96Mi"}, limits: {memory: "256Mi"}},
        securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true,
          capabilities: {drop: ["ALL"]}}}]}}' |
    kubectl --namespace "$NAME" apply --filename - >/dev/null
  for _ in {1..400}; do
    phase=$(kubectl --namespace "$NAME" get pod "$pod" --output jsonpath='{.status.phase}')
    case $phase in
      Succeeded)
        kubectl --namespace "$NAME" logs "$pod" >"$1"
        return ;;
      Failed)
        kubectl --namespace "$NAME" logs "$pod" --tail 5 >&2
        fail "The data could not be read." ;;
    esac
    sleep 2
  done
  fail "The data could not be read: the pod $pod is still \"$phase\"."
}
content() { jq --sort-keys --compact-output .books "$1"; }
show() {
  jq --raw-output '.books | to_entries[] | "   \(.key): \(.value.settled_calls) settled calls, " +
    "\(.value.charged_nanos) nano-dollars in the records, \(.value.spent_nanos) in the budgets, " +
    "\(.value.wrong_budgets) budgets that differ from their records"' "$1"
}

aws eks update-kubeconfig --name "$NAME" >/dev/null
image=$(kubectl --namespace "$NAME" get deployment control \
  --output jsonpath='{.spec.template.spec.containers[0].image}')
there=$(state)
if [[ -n $there ]]; then
  echo "== a copy of an earlier run is still there"
  asked=yes
  remove_copy || fail "It could not be removed."
  asked=""
fi

echo "== what the database holds now"
books "$WORK/before"
sleep 10
books "$WORK/again"
show "$WORK/before"
[[ $(content "$WORK/before") == "$(content "$WORK/again")" ]] ||
  fail "Somebody is using the server: the data changed within seconds. Stop that, then run this again."
jq --exit-status '[.books[].settled_calls] | add > 0' "$WORK/before" >/dev/null ||
  fail "There is no call in the records, so nothing would be proved. Make some calls first."
# Between the two looks, which found the same. So the copy must hold exactly this.
moment=$((($(jq .now "$WORK/before") + $(jq .now "$WORK/again")) / 2))
echo "   the moment to restore: $(date --utc --date "@$moment" +%FT%TZ)"
echo "   You can make one more call now: the copy must not have it."

echo "== waiting until AWS has stored the log up to that moment. Press a key now and then"
for try in {1..90}; do # AWS stores it every five minutes, once the first backup is ready
  latest=$(aws rds describe-db-instances --db-instance-identifier "$NAME" --output text \
    --query 'DBInstances[0].LatestRestorableTime')
  [[ $latest != None ]] && (($(date --date "$latest" +%s) >= moment)) && break
  [[ $try == 90 ]] && fail "AWS still cannot restore that moment after 45 minutes."
  sleep 30
done

echo "== restoring. Usually 10 to 30 minutes. Press a key now and then"
group=$(aws rds describe-db-instances --db-instance-identifier "$NAME" --output text \
  --query 'DBInstances[0].VpcSecurityGroups[0].VpcSecurityGroupId')
[[ $group == sg-* ]] || fail "The security group of the database is unknown."
began=$(date +%s)
asked=yes # from here on, whatever happens, "finish" removes the copy
aws rds restore-db-instance-to-point-in-time --source-db-instance-identifier "$NAME" \
  --target-db-instance-identifier "$COPY" --restore-time "$(date --utc --date "@$moment" +%FT%TZ)" \
  --db-subnet-group-name "$NAME" --vpc-security-group-ids "$group" --no-publicly-accessible --no-multi-az \
  --tags Key=Project,Value=llm-gateway --output text --query DBInstance.DBInstanceStatus
for try in {1..240}; do
  now=$(state)
  [[ $now == available ]] && break
  [[ $try == 240 ]] && fail "The copy is still \"$now\" after an hour."
  ((try % 8)) || echo "   $((($(date +%s) - began) / 60)) minutes: $now"
  sleep 15
done
ready=$(date +%s)
read -r host open < <(aws rds describe-db-instances --db-instance-identifier "$COPY" --output text \
  --query 'DBInstances[0].[Endpoint.Address,PubliclyAccessible]')
[[ $open == False ]] || fail "The copy has a public address."

echo "== comparing"
books "$WORK/after" "$host"
answered=$(date +%s)
show "$WORK/after"
if [[ $(content "$WORK/before") != "$(content "$WORK/after")" ]]; then
  diff <(jq --sort-keys .books "$WORK/before") <(jq --sort-keys .books "$WORK/after") >&2 || true
  fail "THE COPY IS NOT THE SAME."
fi
jq --exit-status '[.books[].wrong_budgets] | add == 0' "$WORK/after" >/dev/null ||
  fail "The copy is the same, but some budgets differ from their records, in both."
books "$WORK/now"
newer=$(jq --slurp '[.[] | [.books[].tables.calls[0]] | add] | .[1] - .[0]' "$WORK/before" "$WORK/now")
echo
echo "The copy holds every row and every sum of the chosen moment."
echo "Calls since that moment, which are only in the real database: $newer"
echo "From the order to a database that AWS calls ready: $((ready - began)) seconds"
echo "From the order to the first complete answer:       $((answered - began)) seconds"
