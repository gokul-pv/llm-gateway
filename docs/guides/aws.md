# On AWS, for a test of some hours

**Status: written, and tested with pretend programs only. Nothing here has run on AWS yet.** It is for task 6.4
of the [milestones](../product/milestones.md): show that the spending cap holds on real machines while things break,
then remove everything. It is not a set-up for customers.

**The day itself, step by step: [aws-day.md](aws-day.md).** Some of its checks can take two weeks, so read it early.

*All outside facts and prices on this page were checked on 2026-12-31, those marked on 2027-01-02.*

```mermaid
flowchart LR
    B[Browser] -->|https| CF1[CloudFront<br>address of the page]
    A[Your app] -->|https| CF2[CloudFront<br>address of the gateway]
    subgraph Private network in Frankfurt
        LB[Load balancer<br>no public address]
        LB --> C[Control API]
        LB --> G[Gateway, 4 to 8 copies]
        C --> P[(Postgres<br>with a standby)]
        G --> P
    end
    CF1 --> LB
    CF2 --> LB
    G -->|once, at the start| K[KMS]
```

*CloudFront* is Amazon's network of servers near the users. We use it only because it gives a free `https://`
address; we have no domain. It keeps no copies of our answers, also not of errors
([AWS](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/HTTPStatusCodes.html)).

## Steps

Once for an AWS account:

1. **Ask AWS for more processors.** In Service Quotas, region Frankfurt (eu-central-1), look at
   [Running On-Demand Standard instances](https://console.aws.amazon.com/servicequotas/home/services/ec2/quotas/L-1216C47A).
   We need 8, and 12 with the load test. [The default is 5](https://docs.aws.amazon.com/ec2/latest/instancetypes/ec2-instance-quotas.html), and an increase can take days.
2. Open AWS CloudShell in Frankfurt, signed in as an administrator but **not as the root user**. Then:

   ```bash
   git clone --depth 1 https://github.com/gokul-pv/llm-gateway
   ./llm-gateway/deploy/aws/bootstrap.sh
   ```

   It makes an alarm at $20, a place for Terraform's state, and the role for GitHub.
3. On GitHub, under **Settings > Environments**, make the environment `aws`. Add yourself as **required reviewer**, leave
   "Prevent self-review" off, and allow only the branch `main`. Add the *variable* (not a secret) `AWS_ACCOUNT` with the number
   that the script printed.
4. Make the package `llm-gateway` public on GitHub, so that the cluster can load the image without a password.
5. Make a second OAuth app for this server ([how](setup.md#sign-in-with-github)). Its addresses come in the next part.

For each test:

1. Start the workflow **Deploy to AWS**. It asks for the commit on
   `main` that you want, and for the digest (`sha256:...`) in the summary of that commit's **Release** run.
   Approve the job `plan`. It creates nothing and writes a list of everything that it would create into the summary.
2. Read the list, then approve the job `create`. It does exactly what the list says.
   **From now on it costs money.** We expect about 30 minutes.
3. The summary of the job shows two addresses. Enter them in the OAuth app.
4. In CloudShell, run `./llm-gateway/deploy/aws/send-secrets.sh`. It asks for the client ID and the client secret.
5. Approve the job `install`.
6. **When you are done, start the workflow "Remove from AWS" and approve it.** It fails if something is left.

If you forget the last step, the workflow **Still running on AWS?** fails every three hours, and GitHub sends an email about it. It
only compares the last deployment with the last successful removal, so it also complains after a deployment that you did not
approve. Running the removal once makes it quiet. GitHub sends the email to the person who made the workflow
([GitHub](https://docs.github.com/en/actions/concepts/workflows-and-actions/notifications-for-workflow-runs)) and switches such
timers off after 60 days without activity in the repository.

## What it costs

| Part | Dollars per hour | Source |
|---|---|---|
| Kubernetes (EKS), a version with standard support | 0.100 | [EKS](https://aws.amazon.com/eks/pricing/) |
| 3 machines `t3.large` | 0.288 | EC2 list |
| Their disks, 3 x 20 GB | 0.008 | EC2 list |
| Their 3 public addresses | 0.015 | VPC list |
| Postgres `db.t4g.small` with a standby. Without: 0.037 | 0.074 | RDS list |
| Its storage, 20 GB with a standby | 0.008 | RDS list |
| Load balancer, and one unit of its use | 0.035 | ELB list |
| KMS key and the database password | 0.002 | [KMS](https://aws.amazon.com/kms/pricing/), Secrets Manager list |
| CloudFront, up to 1 TB and 10 million requests a month | 0 | [CloudFront](https://aws.amazon.com/cloudfront/pricing/pay-as-you-go/) |
| **Together** | **0.53** | |

So **about $5.30 for 10 hours and $13 for 24**, without tax.

- "List" is AWS's public price list for Frankfurt, for example
  [EC2](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/current/eu-central-1/index.csv) (280 MB; put
  `AmazonRDS`, `AWSELB`, `AmazonVPC` or `AWSSecretsManager` in its place for the others). Prices by the month are divided by 730 hours.
- **Can be more:** `t3` machines pay $0.05 for each processor hour above 30% of use. At full load all the time, that is up to
  $0.21 an hour for the three.
- **Not read from AWS's list:** traffic between the two zones. We remember $0.01 for each GB and direction; for a test it is cents.
- Terraform's state stays in S3 after the removal and costs less than a cent a month.
- The alarm is not a brake. AWS counts costs
  [8 to 12 hours late](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html), and it counts the whole account.

### Where we saved, and where not

| Choice | Why |
|---|---|
| Machines with public addresses, no NAT gateway | Saves about $0.04 an hour and a part that can fail. No rule lets anybody reach them from the internet. For customers, private machines are better |
| Three machines | One can be lost, and the other two still hold all copies |
| Not "spot" machines, which AWS can take back | Saves perhaps $0.20 an hour, but then a test would not know who broke it |
| A standby for Postgres | Without it there is no failover to test. AWS says [60 to 120 seconds](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZ.Failover.html). To save it, change `database_standby` in `deploy/terraform/main.tf` |
| Kubernetes 1.37 | [Standard support until 2027-12-01](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html). An old version costs six times as much |

## A silent call is cut after 120 seconds

**CloudFront waits at most [120 seconds](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/cloudfront-limits.html#limits-web-distributions)
for the next piece of an answer. The gateway waits up to 300 for a silent provider.** We set the 120; the default is 30. The load
balancer waits 310, so it is never the first to give up.

| Call | What happens |
|---|---|
| With `"stream": true`, after the provider began to answer | Fine, however long it takes. The gateway sends a line every 15 seconds. There is [no limit for the whole answer](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/DownloadDistValuesOrigin.html#response-completion-timeout) unless we set one |
| With `"stream": true`, but the provider sends not even the first lines (the headers) of its answer for 120 seconds | Cut. The gateway's own lines begin only after those headers |
| Without streaming, and the model needs more than 120 seconds | Cut, although the provider still works |

**What the caller sees:** status 504 with a page from CloudFront, not the gateway's own JSON. CloudFront
[does not send a `POST` again](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/DownloadDistValuesOrigin.html#DownloadDistValuesOriginResponseTimeout)
by itself. But **OpenAI's library does**, twice by default, and each try is a new call.

**What it costs:** a cut call is still charged. Without streaming, the gateway goes on until the provider has answered and
charges the real cost. With streaming it charges the full reservation. The cap holds in both cases, but the tries of the library
can cost up to three times the price of one answer that nobody gets.

**What to do:** use streaming for everything that can take longer than a minute. Where that is not possible, set `max_retries=0`.
AWS can [raise the 120 seconds](https://console.aws.amazon.com/support/home#/case/create?issueType=service-limit-increase) for an account on
request. For our test this is not worth it.

## Who the caller is

Sign-ins are limited to ten a minute for each address, so the control API must see the caller's real address, and nobody may invent
one. The address travels in the header `X-Forwarded-For`, a list that each station adds to:

| Station | What it does |
|---|---|
| Caller | Can send any list it likes |
| CloudFront | Adds the address that it really sees [at the end](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/RequestAndResponseBehaviorCustomOrigin.html#RequestCustomIPAddresses) |
| Load balancer | By default it would add CloudFront's address after that. We set [`preserve`](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/x-forwarded-headers.html#x-forwarded-for): it changes nothing |
| Uvicorn, the web server of the control API | Looks at the header only if the connection comes from a trusted address. Then it reads the list **from the end** and takes the first address that is not trusted |

So the last address is always the one that CloudFront saw, and what the caller sent before it does not count. We trust only the two
small networks (`10.0.64.0/24` and `10.0.65.0/24`) in which nothing but the load balancer lives.

**Why not leave the default?** AWS does not say which of its addresses the load balancer would add. If it is a public one of
CloudFront, all people would share a few addresses, and ten sign-ins would shut everybody out. We could trust all of CloudFront's
addresses, but anybody can rent a CloudFront of their own and
[change the header there](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/RequestAndResponseBehaviorCustomOrigin.html#RequestCustomIPAddresses).

**Can somebody go around CloudFront?** No. The load balancer has no public address. CloudFront reaches it inside AWS, as a
[VPC origin](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-vpc-origins.html), which belongs to our
account. So we need no secret header. A pod in our cluster can reach the control API directly, but not from a trusted address.

[A test](../../backend/tests/test_real_caller.py) runs the real control API and shows all of this for uvicorn, with invented lists. That
CloudFront and the load balancer send what their documents say is **not tested yet**. Check it first on AWS: sign in ten times from one
network, then once from another.

## Secrets

| Secret | Where it is | Who can read it |
|---|---|---|
| Password of the owner of the tables | Made by AWS, in Secrets Manager. A copy is in the cluster, for the migration | Never in Terraform's state ([AWS](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/rds-secrets-manager.html)) |
| Password of the programs, GitHub's client secret | In the cluster only | Administrators of the cluster |
| The key that opens provider keys | Locked by KMS, in the cluster ([decision 26](../decisions/0026-kms-opens-the-key-once.md)) | The gateway, and an administrator of the account |

- AWS changes the owner's password after seven days. A migration after that needs the new one: delete the Secret
  `llm-gateway-owner` and copy the address again. Our test does not last that long.
- **The role for GitHub is an administrator of the cluster**, so it could read the Secrets there. Only the environment `aws` of this
  repository on `main` can take it, after your approval. What it can make at AWS has a fixed limit, so it cannot make itself stronger.
- `send-secrets.sh` can run again to correct the GitHub values. It never replaces the key pair.
- **After the removal, everything is gone:** provider keys, accounts and records.

## What is not as good as it should be

- **CloudFront to our pods is `http`, inside AWS's network.** A certificate there needs a domain. Provider keys that people type in
  pass this part unencrypted by us.
- CloudFront's free address also accepts [old versions of TLS](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/DownloadDistValuesGeneral.html#DownloadDistValues-security-policy).
  Only an own domain can change that.
- The connection to Postgres is encrypted, but the programs do not check the server's certificate (`sslmode=require`).
- The door of the cluster's API is open to the internet, because GitHub's machines have changing addresses. It needs an AWS identity.
- The list of what will be created, and the number of the AWS account, can be read by everybody in the logs of this public repository.
  Neither opens a door.

- **In the first seconds of a new pod, the network rules do not hold yet.** AWS's network program sets them up beside the start of the pod, and until
  then [everything is allowed](https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy-configure.html) (2027-01-02). Its strict way closes this, but then every pod of the cluster needs a rule, also AWS's own. Our
  programs accept no call before they have started, so we leave it for the test.

## What Terraform does not know

Two scripts of the test day make things outside Terraform, because they live for an hour and the owner runs them without a change to the
workflow: [`restore.sh`](../../deploy/aws/restore.sh) a second database, and [`load.sh`](../../experiments/cluster/aws/load.sh) one more machine. Both remove
them again. If that fails or is forgotten, `remove.sh` finds them by name and removes them **first**: they use the network, and Terraform could not remove that before.

## If something goes wrong

| What you see | Do this |
|---|---|
| `create` fails with `VcpuLimitExceeded` | Step 1 above |
| `create` fails with something about the free tier | The account is on AWS's free plan: [change it](aws-day.md#two-weeks-before) |
| `create` fails because the database class does not support the version | [Known doubt](aws-day.md#two-weeks-before): another `instance_class` in `deploy/terraform/database.tf` |
| `create` fails in the middle | Start the whole workflow again, because its list is used up, or run the removal. Both know what is there already |
| "Your account must be verified" from CloudFront | A new account: ask AWS support to verify it. Others waited [2 to 9 days](aws-day.md#two-weeks-before), so try it early. Meanwhile run the removal |
| The removal fails and lists something | Run it once more. If it stays, delete it by hand in the console: it can cost money |
| A KMS key "pending deletion" after the removal | Nothing. AWS waits at least [7 days](https://docs.aws.amazon.com/kms/latest/developerguide/deleting-keys.html) |
| No copy of the gateway starts, and the log says `KMS did not open` or `KMS did not answer` | The first: identity or key. The second: the network rule for `169.254.170.23` or for the internet |
