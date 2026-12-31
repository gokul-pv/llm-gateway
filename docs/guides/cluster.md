# A test cluster on the development server

Kubernetes runs programs on one or many machines and starts them again when they stop. *kind* makes such a
cluster inside one container. Never run this on the laptop, it has too little memory.

```bash
./deploy/tools.sh    # once, and again after the server slept
make cluster         # from nothing to a first streamed answer, 2 to 5 minutes
make cluster-check   # network rules, unsigned images, no shell
make cluster-down
```

`make cluster` again builds the changed programs and installs them as a new version.

| Where | What |
|---|---|
| `http://127.0.0.1:8001` | Control API and web page |
| `http://127.0.0.1:8002` | Gateway |
| `http://127.0.0.1:8003` | The pretend GitHub |

Everything outside our programs is a pretend one: the providers, GitHub, and a Postgres that forgets all when it
stops. **Never enter a real key there.** The keys of the cluster are random and made at the start.

To look inside:

```bash
export KUBECONFIG=~/.kube/kind-llm-gateway
kubectl --namespace llm-gateway get pods
kubectl --namespace llm-gateway logs --selector app.kubernetes.io/component=gateway
```

## A new version

One of the four gateway copies gets it first ([why and how](../decisions/0027-how-a-new-version-goes-out.md)).
Without monitoring nothing can judge it, so it waits for you:

```bash
kubectl --namespace llm-gateway get rollout gateway
# go on
kubectl --namespace llm-gateway patch rollout gateway --subresource status --type merge -p '{"status":{"pauseConditions":null}}'
# or go back
kubectl --namespace llm-gateway patch rollout gateway --subresource status --type merge -p '{"status":{"abort":true}}'
```

## The parts

| File | What it is |
|---|---|
| [`deploy/Dockerfile`](../../deploy/Dockerfile) | One image for both programs: no shell, not root, works on a read-only disk |
| [`deploy/chart/`](../../deploy/chart/values.yaml) | The Helm chart: our programs, rules and limits, for any cluster |
| [`deploy/kind/`](../../deploy/kind/up.sh) | What only the test cluster needs |
| [`release.yml`](../../.github/workflows/release.yml) | Builds, scans, stores and signs an image after each merge |
