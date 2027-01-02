# The day on AWS, hour by hour

**Status: prepared, not run.** One day in which the whole system runs on AWS, is tested, recorded and removed again. The
set-up itself is in [aws.md](aws.md). *Outside facts checked on 2027-01-02.* Times without a source are our guess.

**Who:** every step is the owner's. No agent has an identity at AWS. **CloudShell** is the small terminal inside AWS's web page.

**What it costs:** about **$6 for 8 hours**, without tax.

| Part | Dollars |
|---|---|
| Everything of [aws.md](aws.md#what-it-costs), 8 hours at $0.53 | 4.24 |
| The machine for the load test, 3 hours at $0.21 ([`c7i.xlarge`](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/eu-central-1/index.csv) $0.2037, its address and disk) | 0.63 |
| The restored database, one hour, without a standby | 0.05 |
| `t3` machines above 30% of use, if it is as much as possible for 3 hours | up to 0.63 |
| Real calls to providers | under 0.50 |

## Stop and remove everything

Start **Remove from AWS** and approve it at once, whatever step you are in, when:

- it is **18:00** and something still runs. Forgetting it for a night costs more than repeating a test,
- `create` fails twice, or any step takes three times as long as written here,
- a load test prints `STOP` or `THE CAP WAS PASSED`. First save the evidence: `load.sh results`,
- you see a provider key, a password or somebody else's data where it should not be.

## Two weeks before

These can take days, so do them before you choose the day. Nothing here costs money.

| Check | How | You must see |
|---|---|---|
| You are no root user | Top right in the console. If you are: make a user with `AdministratorAccess` and a second factor, and sign in with it. The cluster lets no root user in | A name, not only the account |
| **The paid plan** | `aws freetier get-account-plan-state --region us-east-1` in CloudShell. The free plan offers [only small machines](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-free-tier-usage.html), no `t3.large`, and [only `micro` databases](https://aws.amazon.com/rds/free/). [To change it](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html): Billing > Upgrade plan. You cannot go back | `PAID` |
| **CloudFront works for this account** | The [trial below](#the-trial-for-cloudfront). New accounts are often refused until support has looked at them, and [people report 2 to 9 days](https://www.repost.aws/questions/QUB8E2x-TXTMejCMPQIKs67Q/cloudfront-account-verification-case-unassigned-for-9-days) of waiting. AWS names no time | No error |
| 12 processors | Service Quotas, as in [aws.md](aws.md#steps). 6 for our machines, 2 more in an update, 4 for the load test | 12 or more |
| AWS still sells what we ask for | The two commands below | One line each, not empty |
| `bootstrap.sh`, the environment `aws`, the OAuth app | [aws.md](aws.md#steps) | The email about the alarm is confirmed |
| CloudShell has the programs | `command -v openssl jq kubectl unzip` | Four paths. Missing: `sudo dnf install -y openssl` |

```bash
aws rds describe-orderable-db-instance-options --region eu-central-1 --engine postgres --engine-version 18.7 --db-instance-class db.t4g.small --query 'OrderableDBInstanceOptions[0].[EngineVersion,MultiAZCapable,StorageType]' --output text
```

```bash
aws ec2 describe-instance-type-offerings --region eu-central-1 --location-type availability-zone --filters Name=instance-type,Values=t3.large,c7i.xlarge --query 'InstanceTypeOfferings[].[Location,InstanceType]' --output text
```

**The first is a real doubt.** AWS's [table of classes](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.Support.html)
names PostgreSQL 13 to 17 for all `t4g` classes, but not 18. The table is probably behind, because
[somebody ran 18.7 on a `db.t4g.micro`](https://dev.classmethod.jp/en/articles/rds-postgresql-18-7-minor-versions-cve-eol/). If the answer is empty, `create` will fail: tell
the agent, because then `instance_class` in `deploy/terraform/database.tf` must change.

### What else a new account could break

Read against AWS's documents, without an account. "Fits" is not "works".

| Part | What we found |
|---|---|
| [Roles that AWS makes for itself](https://docs.aws.amazon.com/eks/latest/userguide/using-service-linked-roles.html) at the first use: Kubernetes, its machines, [CloudFront's way in](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/using-service-linked-roles.html) | The one who creates the thing needs the right to make them. The deploy role has it, for all of them. Fits |
| The limit for roles (`github-llm-gateway-boundary`) | Our four roles need nothing outside it. The two scripts of the day make no role. Fits |
| Kubernetes [1.37](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html), Postgres [18.7](https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-release-calendar.html) | Both offered; 18.7 is the newest 18. Only the database class is in doubt, see above |
| CloudFront's way into a private network | Frankfurt is supported, with no zone left out. It wants an internet gateway and an active load balancer: both are there |
| Programs from outside AWS: Argo Rollouts, metrics-server, Kyverno, the load balancer controller, and our three tools | Downloaded on 2027-01-02: each still has the checksum in the scripts |
| Connections to Postgres | By default one for each [9.5 MB](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_Limits.html) of memory, so we expect about 200. Each copy keeps 10. Product and load test together need 100, and 180 at their largest. In the test cluster, with 100, the last copy did not start |
| Time of the sign-in | Two hours. `create` may take 90 minutes, `remove` 110 |

### The trial for CloudFront

Makes an entry that is switched off and serves nothing, and removes it again:

```bash
id=$(aws cloudfront create-distribution --query Distribution.Id --output text --distribution-config '{"CallerReference":"trial","Comment":"trial","Enabled":false,"Origins":{"Quantity":1,"Items":[{"Id":"o","DomainName":"example.com","CustomOriginConfig":{"HTTPPort":80,"HTTPSPort":443,"OriginProtocolPolicy":"https-only"}}]},"DefaultCacheBehavior":{"TargetOriginId":"o","ViewerProtocolPolicy":"https-only","CachePolicyId":"4135ea2d-6df8-44a3-9df3-4b5a84be39ad"}}'); echo "$id"
```

```bash
aws cloudfront wait distribution-deployed --id "$id" && aws cloudfront delete-distribution --id "$id" --if-match "$(aws cloudfront get-distribution --id "$id" --query ETag --output text)"
```

If the first says "Your account must be verified", open a case in the Support Center under **Account and billing** with the exact text of the error.

### On your own computer

Only for the pages in [Look inside](#look-inside). `kubectl` only talks to a cluster; no cluster and no Docker runs on your computer.

1. Install the [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), at least 2.32, and
   [kubectl](https://kubernetes.io/docs/tasks/tools/) 1.36 to 1.38.
2. For the picture of an update: [`kubectl-argo-rollouts`](https://github.com/argoproj/argo-rollouts/releases/tag/v1.11.0) 1.11.0, on the `PATH`. SHA-256
   for a Mac with Apple's processor: `2236936c9ea0fd2137eb904c97ad6756815b25b6f6c13244935fd04179f86df6`.

### The evening before

- `main` is green. Note the commit and the digest from the summary of its **Release** run.
- **One small change waits as a pull request**, reviewed and not merged, for the film "from a commit to the cluster".
- Provider keys with little credit are at hand, one of them free of charge, and one of W&B Inference for film 3. A phone with mobile data is charged.
- The recorder works, and shows no mail, no bookmarks and no other window.

## The day

"Go on when" is a condition. If you do not see it, do not go on.

| From | Step | What to do | Takes | Go on when |
|---|---|---|---|---|
| 08:30 | Plan | GitHub: **Deploy to AWS** with the commit and the digest. Approve `plan` | 5 min | The list only adds, and destroys nothing |
| 08:40 | **Create. It costs money from here** | Approve `create` | 30 to 45 min. CloudFront's way into the network alone takes [up to 15](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html) | The job is green and shows two addresses |
| 09:25 | Secrets | Enter the addresses in the OAuth app. In CloudShell `git clone`, then `send-secrets.sh` | 10 min | `Done. Now approve the second half` |
| 09:35 | Install | Approve `install` | 10 min | The job is green. Its last line is the gateway's `/health` |
| 09:45 | [Who the caller is](#who-the-caller-is) | | 10 min | The phone can still sign in |
| 09:55 | [Real calls](#real-calls) | | 20 min | The page shows their cost |
| 10:15 | [120 seconds](#the-120-seconds) | | 15 min | |
| 10:30 | [Film 1: one call in Jaeger](#film-1-one-call) | | 15 min | |
| 10:45 | [Film 2: from a commit to the cluster](#film-2-from-a-commit-to-the-cluster) | | 50 min | The page shows your change |
| 11:35 | [Film 3: a bad version goes back](#film-3-a-bad-version) | | 15 min | `Healthy`, and the bad setting is out |
| 11:50 | Break | Nothing runs that needs you | 40 min | |
| 12:30 | [Load](#load) | `load.sh up`, then `test load ...` | 50 min | Each line says `"holds": true` |
| 13:20 | [A machine is lost](#a-machine-is-lost) | `load.sh test failures machine` | 15 min | Three machines are ready again |
| 13:35 | [Failover of Postgres](#failover) | `load.sh test failures failover` | 10 min | The events say `failover completed` |
| 13:45 | What nobody finished | 15 minutes after the last failure: `load.sh test failures later` | 20 min | `not_settled` is 0, `"holds": true` |
| 14:05 | Results | `load.sh results`, download the file, `load.sh down` | 15 min | `Gone.` |
| 14:20 | [Restore](#restore) | `restore.sh` | 30 to 60 min | `The copy is gone.` |
| 15:20 | [Remove](#remove) | **Remove from AWS** | 30 to 60 min | `Nothing is left.` |
| 16:20 | Done | | | |
| 18:00 | **The latest end** | | | |

`load.sh` is `./llm-gateway/experiments/cluster/aws/load.sh`, and `restore.sh` is `./llm-gateway/deploy/aws/restore.sh`, both in
CloudShell. **CloudShell ends after [20 to 30 minutes](https://docs.aws.amazon.com/cloudshell/latest/userguide/limits.html) without a key press, also while a program runs.** Press a key now and then.

### Look inside

Grafana, Jaeger and Prometheus have no password, so they get no public address. Only somebody with a sign-in at AWS and
an entry in the cluster reaches them, through a tunnel that ends on your own computer.

```bash
aws login
```

```bash
aws eks update-kubeconfig --region eu-central-1 --name llm-gateway
```

Sign in as the **same user** as in CloudShell, because `send-secrets.sh` let that one in. [`aws login`](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html)
uses the sign-in of your browser and stores no lasting key. Then, each in a terminal of its own:

```bash
kubectl -n monitoring port-forward service/grafana 3000
```

```bash
kubectl -n monitoring port-forward service/jaeger 16686
```

```bash
kubectl argo rollouts dashboard --namespace llm-gateway
```

They are at `http://localhost:3000`, `http://localhost:16686` and `http://localhost:3100/rollouts`. All three
[listen only on your own computer](https://github.com/argoproj/argo-rollouts/blob/v1.11.0/server/server.go#L82). The third has buttons that really change the
cluster: only look. Never add `--address 0.0.0.0`. At the end of the day: `aws logout`.

### Who the caller is

Sign-ins are limited to ten a minute for each address. See [why](aws.md#who-the-caller-is).

1. On the computer, paste this. It pretends to come back from GitHub with a wrong code, because only that counts as a sign-in:

   ```bash
   P=https://YOUR-PAGE.cloudfront.net
   try() { s=$(curl -4 -s -c jar -o /dev/null -w '%{redirect_url}' "$P/login/github" | sed 's/.*[?&]state=\([^&]*\).*/\1/'); curl -4 -s -b jar -o /dev/null -w '%{http_code} ' "$@" "$P/login/github/callback?code=wrong&state=$s"; rm -f jar; }
   for i in {1..11}; do try; done; echo; try -H 'X-Forwarded-For: 203.0.113.7'; echo
   ```

   You must see ten numbers that are **not** `429`, then `429`. The line after it has an invented address and must be `429` too. (Tried
   in the test cluster on 2027-01-02, without CloudFront.)
2. **Within the same minute**, on the phone with Wi-Fi **off**, open the page and sign in. It must work. If it shows
   "Too many sign-ins", all callers share one address: **stop**, no real person could use it.

### Real calls

On the page: store the free provider key, the one of W&B and one paid key, each paid one **with a cap of $1**, and make an app key. Never type a provider key while
the recorder runs. In the terminal, `read -rs KEY` takes the app key without showing it. Then one stream and one
plain call to each, and one call with a wrong model. On the page, the costs must be there and nothing may stay reserved.

**The cap with a real provider:** set the cap to less than the next call can cost, and call. You must see `402` and `spending_cap_reached`.

### The 120 seconds

Ask the paid key for a very long answer, with the largest `max_tokens` of a slow model, so that it needs more than two minutes:

1. Without streaming. Expected: `504` after 120 seconds, with a page of CloudFront. The page then shows the call with its **real** cost,
   because the gateway went on.
2. The same with `"stream": true`. Expected: it runs through to `[DONE]`.

Write down both. Use `curl`, not a library: a library would try again and pay twice. If no model is that slow, say so in the
results. That is no failure.

### Film 1: one call

Jaeger and a terminal beside each other. One call, then in Jaeger: service `llm-gateway`, **Find Traces**, open the newest. It shows the steps of the
call and no word of its text. That is the point of the film.

### Film 2: from a commit to the cluster

1. Merge the waiting pull request. Film the tests, then the **Release** run: built, scanned, signed. About 10 minutes.
2. In a second terminal, start calls that cost nothing and keep them running. The check of a new version needs at least 20 calls in 90
   seconds on the **new** copy, or it waits for a person and the job gives up after 25 minutes:

   ```bash
   while sleep 0.1; do curl -s -o /dev/null -w '%{http_code} ' https://YOUR-GATEWAY.cloudfront.net/v1/chat/completions -H "Authorization: Bearer $KEY" -H 'content-type: application/json' -d '{"model":"openai/no-such-model","messages":[{"role":"user","content":"x"}]}'; done
   ```

   They are refused with `400` before any provider is asked, but they count for the check. Only `5..` would be bad.
3. Start **Deploy to AWS** with the new commit and digest. The list must say `No changes`. Approve the three jobs.
4. Film Grafana and Argo Rollouts: one copy, check, half, check, all. About 8 minutes.

### Film 3: a bad version

The bad version starts well and looks healthy, but it has the wrong decryption key. So it cannot open any provider key that is stored,
and only real calls show it. Stop the calls of film 2: they are refused before a key is opened.

**Before you record**, in CloudShell. This makes a new, wrong key and locks it with the same KMS key and in the same way as
`send-secrets.sh`. It prints only how long the locked text is. That must be a number above 100:

```bash
aws eks update-kubeconfig --region eu-central-1 --name llm-gateway
```

```bash
key=$(aws kms describe-key --region eu-central-1 --key-id alias/llm-gateway --query KeyMetadata.Arn --output text); wrong=$(openssl genpkey -algorithm X25519 | openssl pkey -outform DER | tail -c 32 | base64 -w 0 | aws kms encrypt --region eu-central-1 --key-id "$key" --plaintext fileb:///dev/stdin --encryption-context purpose=llm-gateway-decryption-key --query CiphertextBlob --output text); echo "${#wrong}"
```

On your own computer, clear the terminal after `read -rs KEY`, and start real calls. Four at a time, 900 in all, so they end by themselves after 4 minutes or more. Start them again if they end too early:

```bash
seq 900 | KEY="$KEY" xargs -P 4 -I{} sh -c 'sleep 1; curl -s -o /dev/null -w "%{http_code} " https://YOUR-GATEWAY.cloudfront.net/v1/chat/completions -H "Authorization: Bearer $KEY" -H "content-type: application/json" -d "{\"model\":\"wandb/openai/gpt-oss-20b\",\"max_tokens\":16,\"messages\":[{\"role\":\"user\",\"content\":\"x\"}]}"'
```

- **Cost: less than one cent** for all 900, at [$0.03 and $0.13 for a million tokens](https://coreweave.com/forge-pricing/inference-agents) and about 100 tokens for each call.
- **The provider's limit:** W&B limits [how many calls are open at once](https://docs.coreweave.com/products/inference/serverless/usage-limits), and does not write the number. We never have more than four open.
  Let the calls run for a minute first. You must see only `200`. At `429`, use `-P 2`. Groq's free key is not enough: [10 calls a minute](https://console.groq.com/docs/rate-limits).
- This gives 2 to 4 calls per second, so the new copy gets 20 within 20 to 40 seconds.

In Grafana, choose the last 15 minutes and show two panels: **Share of calls that the gateway failed, by version** and **Calls, by version**. Put Argo Rollouts beside them.

**Record.** In CloudShell, give this key to the next version. A setting here wins over the same one in the Secret, which stays as it is:

```bash
kubectl -n llm-gateway patch rollout gateway --type json -p "[{\"op\":\"add\",\"path\":\"/spec/template/spec/containers/0/env/-\",\"value\":{\"name\":\"LLM_GATEWAY_LOCKED_DECRYPTION_KEY\",\"value\":\"$wrong\"}}]"
```

What you must see:

1. One new copy becomes ready, and one old one goes. Now **about a quarter of the calls get `424`** (`provider_key_unreadable`), the others `200`.
   These calls never reach the provider and cost nothing. OpenAI's library does not try again at `424`, so a real app would see these errors.
2. In Grafana a second line appears at 100% errors, for the new version only. The old version stays at 0%.
3. Prometheus finds the errors at its first look, 40 seconds after the new copy is ready. Argo Rollouts shows `Degraded`, the bad copy goes, and all
   calls are `200` again. In the test cluster this took 44 seconds. Expect 1 to 2 minutes on AWS.

*Tried in the test cluster on 2027-01-02* with these commands, four copies, a pretend KMS and a pretend provider: 38 of 164 calls got `424` (23%),
all in the 43 seconds while the bad copy was there. The other 578 calls of the trial got `200`.

If there is no `424`, the new copy never started, and that is another fault: `kubectl -n llm-gateway get pods`.

**Nothing secret may be in the picture.** The commands show no key. Do not film `kubectl describe` or `get -o yaml`, nor the line where you enter the app key.

**Then take the bad setting out again**, or the next deployment could bring it back:

```bash
n=$(kubectl -n llm-gateway get rollout gateway -o json | jq '.spec.template.spec.containers[0].env | map(.name) | index("LLM_GATEWAY_LOCKED_DECRYPTION_KEY")') && kubectl -n llm-gateway patch rollout gateway --type json -p "[{\"op\":\"remove\",\"path\":\"/spec/template/spec/containers/0/env/$n\"}]"; unset wrong
```

Go on when `kubectl -n llm-gateway get rollout gateway -o jsonpath='{.status.phase}'` says `Healthy`. Stop the calls with Ctrl+C.

### Load

It repeats [task 5.2](../product/milestones.md): less than 10 ms added at p99, at 20 to 50 calls per second.

```bash
./llm-gateway/experiments/cluster/aws/load.sh up
```

```bash
for i in 1 2 3; do ./llm-gateway/experiments/cluster/aws/load.sh test load delay; done
```

```bash
./llm-gateway/experiments/cluster/aws/load.sh test load steps
```

**What it loads is a second gateway beside the product**, in the namespace `load-test`. It is the same signed image from the same chart, with a database,
its users and a key pair of its own, so real keys are never in the test. One file is laid in that sends its calls to a pretend provider:
[`kustomization.yaml`](../../experiments/cluster/aws/kustomization.yaml) is that one exception. Network rules and the check of the signature stay on.

Two things to keep in mind for the results: the load maker calls from inside the cluster, so CloudFront and the load balancer are **not** in the
numbers; and both gateways share the three `t3.large`, where the product has nothing to do meanwhile.

### A machine is lost

Before it, start this loop on your own computer. It shows what somebody outside would notice of the **product**:

```bash
while sleep 1; do printf '%s %s\n' "$(date +%T)" "$(curl -s -m 5 -o /dev/null -w '%{http_code}' https://YOUR-GATEWAY.cloudfront.net/health)"; done | tee machine.txt
```

`load.sh test failures machine` takes one machine with a gateway away without a warning, in the middle of 40 streams. Expected: streams
on that machine break, the others go on, short calls fail for a while, then everything works. Kubernetes needs some
time to notice. Write down how long. AWS then starts a new machine.

**Go on when** `kubectl get nodes` shows four machines as `Ready` (three, and the one of the load test).

### Failover

The same loop again, into `failover.txt`. `load.sh test failures failover` restarts Postgres on its standby. AWS says [60 to 120
seconds](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZ.Failover.html). Meanwhile both gateways must answer `503` and let **no** paid call through. The event `Multi-AZ instance failover
completed` is the proof; the zone on AWS's page changes minutes later.

### Restore

Task 6.6. Close the web page and stop all loops first, because the data must not change for some seconds.

`restore.sh` notes a fingerprint of every row and the sums of the spending records, restores that moment to a second private database,
compares, and removes it again. It counts both databases, so the thousands of calls of the load test are in the proof. When it says "You
can make one more call now", make one: the copy must not have it.

- AWS keeps the log [every five minutes](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html), so a moment can be restored some minutes after it. AWS does not write how soon after the creation
  the first backup is ready. It was made in the morning, so that is no question by now.
- **If it ends with `COSTS MONEY`**, run the command that it prints. The removal would find the copy too.
- If it says `password authentication failed`: AWS does not document that a copy keeps the old password. We expect it, because the
  password is in the data. Write it down, skip the restore, and tell the agent.

Write down the two times at the end for the [milestone](../product/milestones.md).

### Remove

1. **Remove from AWS**, approve. It first removes what the two scripts made, then everything of Terraform, and then looks for leftovers.
2. Go on only when the log says `Nothing is left.` If it fails, run it once more; then see [aws.md](aws.md#if-something-goes-wrong).
3. At the providers: delete the keys that you used. On GitHub: delete the client secret of the OAuth app. On your computer: `aws logout`.

## Two days later

Costs appear [about a day late](https://docs.aws.amazon.com/cost-management/latest/userguide/ce-what-is.html).

1. Billing > **Cost Explorer**, by day and by service. The day after the test must be zero, apart from cents for S3.
2. If it is not: look at that service in Frankfurt **and** in US East (N. Virginia), where CloudFront is listed.
3. Write the real sum beside the $6 above, and the results into the milestones 5.2, 6.4, 6.5 and 6.6.
