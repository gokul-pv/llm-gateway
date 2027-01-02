# Milestones and tasks

The **MVP is M1 to M4**. M5 and M6 make it ready for real use. Every task has a check
that can pass or fail. Size: S is up to a day, M a few days, L about a week, for one
person. Sizes are guesses. "Role" is who would do it in a team.

We build only what the next check needs. A layer, setting or table for a possible future
need waits until someone needs it. Tests, security, clear errors and the audit log are
never optional.

A milestone is finished when its checks pass in CI, its documents are updated and the
[threat model](../security/threat-model.md) shows what is now built.

## M0. Foundation and proof

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 0.1 | Plan, decisions, threat model | Architect | M | Done: this folder |
| 0.2 | Experiments: delay, cap, compatibility, security | Backend | M | Done: `uv run pytest` passes |
| 0.3 | Run the cap tests on Postgres | Backend | S | Done 2026-12-28: `REQUIRE_POSTGRES=1 uv run pytest experiments/cap` passes |
| 0.4 | Measure the delay of reserving in Postgres | Backend | S | Done on a laptop 2026-12-28: [raw results](../../experiments/cap/speed.json) saved, decision 4 updated |
| 0.5 | GitHub repository with CI and branch protection | Platform | S | Done 2026-12-28: [a pull request with a failing test](https://github.com/gokul-pv/llm-gateway/pull/2) could not be merged, and nobody is on the list of people who may bypass the rules. A branch must also be up to date with `main` |
| 0.6 | Prove the secret scan | Security | S | Done 2026-12-28: a commit with a planted fake key was blocked on the laptop, and the check failed in CI |
| 0.7 | Repeat 0.4 on the development server | Platform | S | Done 2027-01-01: [results](../../experiments/README.md#the-same-in-the-finished-product). It holds, except for more than about 200 calls per second on one key. Raw results saved; decision 4 says whether 5 ms at p99 holds |

## M1. Login and safe keys

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 1.1 | Control API with settings that stop startup when wrong | Backend | S | **Built and tested:** a wrong, missing or misspelled setting ends the program |
| 1.2 | Tables and migrations | Backend | M | **Built and tested** for the first tables: up, down and up again works on an empty and on a filled database. Each later change must pass the same test |
| 1.3 | GitHub login and sessions, open to anyone with a GitHub account | Backend | M | **Built and tested** with a pretend GitHub ([decision 13](../decisions/0013-login-details.md)): a wrong `state`, a reused code and a change sent from another website are refused; an ended session stops working at once. The first login with the real GitHub worked on 2026-12-30 |
| 1.4 | Encrypt provider keys with a key pair: the control API has only the half that encrypts | Security | L | **Built and tested** ([decision 12](../decisions/0012-key-pair.md)): the standard's own test values pass, a key moved to another owner does not decrypt, and the control API does not start if it is given the half that decrypts |
| 1.5 | Gateway keys: one per app, with a name; shown once and stored as a hash | Backend | S | **Built and tested** ([decision 14](../decisions/0014-gateway-keys-and-audit-log.md)): the key is not in a database dump. A cancelled key stops working at once, but its row and name stay. Its past costs stay too (3.8) |
| 1.6 | Login needed on every route by default | Security | S | **Built and tested:** a test finds all routes itself, calls them without a login, and fails if a new one is public |
| 1.7 | Planted-key search | Security | S | A fake key goes through every route, including errors; a search of logs, traces and a database dump finds nothing. **Built and tested** for the answers, log, database, numbers and traces of both programs |
| 1.8 | Two customers kept apart | Security | M | **Built and tested** for the control API: for every route, customer A gets "not found" for B's data. The test finds the routes itself and fails for one that nobody described. Each later route must be added to it |
| 1.9 | Audit log: who added, changed or removed a key, cap or backup list | Security | M | **Built and tested** for gateway keys, provider keys and caps ([decision 14](../decisions/0014-gateway-keys-and-audit-log.md)): each change adds exactly one entry, or fails together with it. The app has its own database user, and Postgres refuses when it tries to change or delete an entry. No entry contains a key. Backups and own prices are in it too. Neither program starts with a user who could change the log |
| 1.10 | Limits, because strangers can sign up: size and time of a request, open calls per gateway key, stored keys per user, login attempts | Security | S | One test per limit: just below passes, just above gets a clear error. **Built and tested** ([details](../decisions/0021-accounts.md)). Open calls count for each customer, and one limit for changes covers all stored things |
| 1.11 | Delete my account | Backend | S | Afterwards no table holds the user's keys, apps, calls or GitHub id, name or email, and their sessions and gateway keys stop working. **Built and tested**, also while calls of this user are running: they and the deletion do not wait for each other. Only a random number and the time of the deletion stay |
| 1.12 | Add, replace and remove a provider key; free, or paid with a cap | Backend | S | **Built and tested** ([decision 16](../decisions/0016-provider-keys-keep-their-budget.md)): a paid key without a cap is refused. **Removing a key and adding it again in the same month does not start a new cap**, and past costs stay. No answer ever contains the key, only its last four characters. An error about a wrong request does not repeat what was sent, as FastAPI does by default |
| 1.13 | Database row rules as a second barrier between customers | Security | M | With the workspace condition removed from a query, Postgres still returns no other customer's rows. **Built and tested** for the control API, with the condition removed from all its queries |

## M2. Forwarding to providers

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 2.1 | Strict request object | Backend | M | **Built and tested:** unknown fields give a clear error that names the field; the incident-2 check passes on the product |
| 2.2 | OpenAI-compatible provider | Backend | S | **Built and tested** with a pretend provider: the unmodified OpenAI library works, streaming or not. An address that is not on our list is never called, and a redirect is not followed |
| 2.3 | NVIDIA, Groq, OpenRouter and W&B Inference ([decision 18](../decisions/0018-providers-in-the-first-release.md)). An app can name any of their models | Backend | M | **Built and tested** with a pretend provider: one set of tests runs for every provider. A field that a provider does not support is refused before money is reserved. **Real answers:** task 2.7 |
| 2.4 | Gemini, both directions | Backend | L | **Built and tested** with 18 answers recorded from the real Gemini, with invented text only: the unmodified OpenAI library reads them, including a full tool-call conversation, and thinking is charged |
| 2.5 | Errors in OpenAI's shape | Backend | M | **Built and tested** with a pretend provider: the library raises the right exception for 400, 401, 402, 429 and 5xx, and does not repeat a call that can never succeed |
| 2.6 | Read rate limits from response headers | Backend | S | **Built and tested:** kept with each call; the page Rate limits shows the last numbers |
| 2.7 | **Daily check with real providers.** Needs keys with a small limit set at the provider. **Ready:** [one command](../../backend/tests/recordings/README.md) records each provider with a free key. All but OpenAI are recorded, which has no free key | QA | M | Real, recorded streams pass the tests from the experiment |
| 2.8 | Guide: which fields are supported or lost | Docs | S | **Built and tested:** a test compares [the page](../guides/providers.md) with what the code really does |
| 2.9 | A comment line every 15 seconds while a provider is silent | Backend | S | **Built and tested:** a provider that pauses for longer does not break the stream, and OpenAI's library ignores the line. Before the first answer there is no line |
| 2.10 | `GET /v1/models` | Backend | S | **Built and tested:** OpenAI's library lists the models that the user has a key and a price for |
| 2.11 | A key marked free works without a price and a cap | Backend | S | **Built and tested** with a pretend provider: such a call succeeds and is recorded, and a key that becomes paid cannot start one. The control API, the guide and the page say that the gateway cannot protect a key wrongly marked free |

## M3. Spending caps

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 3.1 | Move the ledger into the product | Backend | M | **Built and tested:** all cap tests run against the product, on Postgres. With the database stopped, a call gets 503 and nothing is sent |
| 3.2 | Prices with start dates | Backend | S | **Built and tested** ([decision 19](../decisions/0019-prices-months-and-refusals.md)): a model without a price is refused on a paid key. A price counts from its date. Input from a cache and long requests have their own price. A user can enter a price for a model that we do not know |
| 3.3 | Charge abandoned calls after 15 minutes | Backend | S | **Built and tested:** the killed-gateway test passes. A call that was only slow still gets its real cost |
| 3.4 | Release the reservation when nothing was sent, or when the provider rejected the call without billing it | Backend | S | **Built and tested:** provider unreachable, then cap unchanged. The same for each status that the provider's documents say is not billed: Gemini and OpenRouter say so, the others do not, so their refusals are still charged in full |
| 3.5 | Safe input limit for each provider | Backend | M | 1,000 varied texts: the real token count is never above our limit. **Passed** for [three open model families](../../experiments/README.md#5-input-tokens), with tools. **Open:** OpenAI, whose tokens only recorded answers can show, and hidden text for output schemas |
| 3.6 | Compare with the real bill | QA | S | Our total and the provider's usage page differ by less than 1% for one day |
| 3.7 | Failover to a backup provider, by the rules of [decision 11](../decisions/0011-failover.md) | Backend | L | **Built and tested** ([details](../decisions/0020-how-failover-works.md)) against pretend providers: one test for each rule. The bill of both providers together stays under their caps |
| 3.8 | One record for every call: app, provider, model, status, delay, tokens and cost. Never the text | Backend | M | **Built and tested** with a pretend provider ([decision 17](../decisions/0017-one-row-per-call.md)): a cancelled app keeps its name and its past costs. Refused and failed calls are recorded too. A planted text is not in a database dump. For every key, the costs in the records equal the spending in its budget |
| 3.9 | Caps start again each calendar month (UTC) | Backend | S | **Built and tested** with a clock set by the test: a full cap accepts calls again on the first of the month. A call that runs over midnight counts in the month in which it started. Calls at the same moment as the change cannot pass either cap |

## M4. Web page and dashboard

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 4.1 | Sign in, add a key, choose free or paid | Frontend | L | **Built and tested** in a real browser with a pretend GitHub: the [whole path](../../backend/tests/test_browser.py). The owner did it with the real GitHub on 2026-12-30, up to a first real call. The page shows who is signed in and has a switch for light and dark ([decision 24](../decisions/0024-name-photo-and-theme.md)) |
| 4.2 | Cap for paid keys; rate limits for both | Frontend | M | **Built and tested:** the page and the API both refuse a paid key without a cap. Google shows its rate limits only in AI Studio, so people copy them from there into the page |
| 4.3 | Dashboard: spending, calls, errors, delay | Frontend | L | **Built and tested:** the numbers equal a direct database query, for each month and each day (UTC) |
| 4.4 | Strict content security policy | Security | S | **Built and tested:** a planted script does not run and cannot send anything ([decision 22](../decisions/0022-the-web-page.md)) |
| 4.5 | Accessibility | Design | M | **Built and tested:** the automatic check finds no problem in light, dark and at 320 pixels. One path was tested with the keyboard only. **Not yet used with a screen reader** |
| 4.6 | Setup guide for users | Docs | S | **A person who has never seen the project makes a first call within 15 minutes** |
| 4.7 | Cost per app on the dashboard | Frontend | S | **Built and tested:** the costs of all apps add up to the total, to the last nano-dollar |
| 4.8 | Choose backup providers for a model; see the audit log | Frontend | M | **Built and tested:** the page names the company that will receive the text, and the user must agree first |
| 4.9 | Delete my account, from the page | Frontend | S | **Built and tested:** the page says what is lost, and asks once more |
| 4.10 | New look, sign-in page and order of the pages ([decision 23](../decisions/0023-the-look-of-the-page.md)) | Frontend | M | **Built and tested:** the checks of 4.4 and 4.5 pass on every page, also on the sign-in page |
| 4.11 | Logs: one row for each call | Frontend | M | **Built and tested:** six recorded calls, replayed through the gateway, give the same rows and tokens as Groq's own log |
| 4.12 | Usage by month, with the cost and tokens of each model and app | Frontend | M | **Built and tested:** the same six calls give the same sums as Groq's own page, 6 calls and 882 tokens |
| 4.13 | Metrics by the minute, and rate limits | Frontend | L | **Built and tested:** the same six calls give the same sums as Groq's own dashboard, and the limits are the numbers of Groq's own answers. A limit is drawn only where its time window fits. **Open:** a live comparison with Groq's dashboard |

## M5. Ready for real load

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 5.1 | Traces, metrics and logs with OpenTelemetry | Platform | M | One call can be followed from start to end, without its text. **Traces and numbers are built and tested** ([decision 25](../decisions/0025-telemetry.md)); logs stay as they are |
| 5.2 | Load test of the full gateway | Platform | M | Under 10 ms added at p99, with encryption and database. **Measured, not reached** on the development server, where everything shares four processors: p50 5 to 7 ms, p99 12 to 18 ms at 20 to 50 calls per second ([results](../../experiments/README.md#6-the-whole-gateway-in-a-cluster)). To repeat on AWS with separate machines: **prepared, not run** ([plan](../guides/aws-day.md#load)) |
| 5.3 | Find the breaking point | Platform | M | A written number: calls per second for one copy and for one key. **Done 2027-01-01:** about 150 streams per second for one copy, whose processor is full first; about 410 for one key in the database ([results](../../experiments/README.md#breaking-point)) |
| 5.4 | Break things on purpose | Platform | M | Every row of [failures](../architecture/failures.md) has a passing test. **Nearly:** tested, and in a cluster with running streams on 2027-01-01 ([results](../../experiments/README.md#failures)). Open: the 10 seconds to connect to a provider |
| 5.5 | Alerts and what to do about them | Platform | S | Each alert is set off once on purpose. **Built** ([guide](../guides/alerts.md)). All five went off on purpose: two on the test cluster, three with the same programs in Docker |

## M6. Kubernetes and AWS

Creating cloud resources costs money, so each step needs the owner's approval.

Docker and Kubernetes run on the **development server**, never on the laptop, which has too
little memory. The load tests of M5 run there too.

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 6.1 | Small containers: not root, no shell | Platform | S | The scan finds no serious known problem. **Built and tested**; one serious problem in `libc6` has no repair yet |
| 6.2 | Helm chart on a cluster on the development server | Platform | M | One command from an empty cluster to a first call. **Built and tested**: `make cluster` ([guide](../guides/cluster.md)) |
| 6.3 | Network rules | Security | S | From inside the gateway, an internal address cannot be reached. **Built and tested** on the test cluster: `make cluster-check` |
| 6.4 | AWS with Terraform | Platform | L | Created and removed again with one command each; cost written down. **Files written and tested with pretend programs, never run on AWS** ([guide](../guides/aws.md)). The day is planned ([timetable](../guides/aws-day.md)): **prepared, not run** |
| 6.5 | Update and go back without downtime | Platform | M | Neither breaks a call during a load test, including long streams. **Built and tested** on the test cluster on 2027-01-01: no stream broke in nine updates with streams of four minutes ([results](../../experiments/README.md#updates)). Not yet on several machines or behind a load balancer |
| 6.6 | Restore a backup | Platform | S | Restored on a new database; time written down. **Prepared, not run on AWS:** the [script](../../deploy/aws/restore.sh) ran on the test cluster with a pretend AWS |
| 6.7 | Signed releases without stored tokens | Security | M | An image that is not signed is refused. **Built and tested** on the test cluster. The image that GitHub signed for `05f985e` started there on 2027-01-01 |
| 6.8 | Practise a leaked key | Security | S | Time from alarm to cancelled key is written down. **Done 2027-01-01** with pretend keys: 0.01 seconds for a gateway key, 13 seconds for the decryption key, without the time a person needs ([guide](../guides/leaked-keys.md)) |

## Order of work for the MVP

The numbers above say what belongs together, not what comes first. One session works at a time, because
the owner found several confusing. Each line is one pull request and starts where the one before ends.

| Order | Tasks |
|---|---|
| 1 | Call records and free keys: 3.8, 2.11 |
| 2 | Providers: 2.3, 2.6, 2.8, 2.9, 2.10 |
| 3 | Money: 3.2, 3.3, 3.4, 3.5, 3.9 |
| 4 | Failover: 3.7 |
| 5 | Accounts: 1.7, 1.10, 1.11, 1.13. **Checkpoint 1:** a user added through the control API adds a free and a paid key and calls each pretend provider through the gateway |
| 6 | Web page: 4.1 to 4.5, 4.7 to 4.9. **Checkpoint 2:** the whole path in a browser |
| 7 | New pages: 4.10, then 4.11, 4.12 and 4.13 |
| 8 | Outside proof: 2.7, 3.6, 4.6. Needs the owner's provider keys and a person who has not seen the project |

## Later

Anthropic (both directions), Cerebras and embeddings come after the first release.

Consumer and enterprise steps, each with its trigger, are in [scaling](../architecture/scaling.md).
