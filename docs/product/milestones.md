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
| 0.7 | Repeat 0.4 on the development server | Platform | S | Raw results saved; decision 4 says whether 5 ms at p99 holds |

## M1. Login and safe keys

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 1.1 | Control API with settings that stop startup when wrong | Backend | S | **Built and tested:** a wrong, missing or misspelled setting ends the program |
| 1.2 | Tables and migrations | Backend | M | **Built and tested** for the first tables: up, down and up again works on an empty and on a filled database. Each later change must pass the same test |
| 1.3 | GitHub login and sessions, open to anyone with a GitHub account | Backend | M | **Built and tested** with a pretend GitHub ([decision 13](../decisions/0013-login-details.md)): a wrong `state`, a reused code and a change sent from another website are refused; an ended session stops working at once. **Open:** one login with the real GitHub |
| 1.4 | Encrypt provider keys with a key pair: the control API has only the half that encrypts | Security | L | **Built and tested** ([decision 12](../decisions/0012-key-pair.md)): the standard's own test values pass, a key moved to another owner does not decrypt, and the control API does not start if it is given the half that decrypts |
| 1.5 | Gateway keys: one per app, with a name; shown once and stored as a hash | Backend | S | **Built and tested** ([decision 14](../decisions/0014-gateway-keys-and-audit-log.md)): the key is not in a database dump. A cancelled key stops working at once, but its row and name stay. Its past costs stay too (3.8) |
| 1.6 | Login needed on every route by default | Security | S | **Built and tested:** a test finds all routes itself, calls them without a login, and fails if a new one is public |
| 1.7 | Planted-key search | Security | S | A fake key goes through every route, including errors; a search of logs, traces and a database dump finds nothing. **Built and tested** for the control API's answers, log and database. **Open:** the gateway, and traces |
| 1.8 | Two customers kept apart | Security | M | **Built and tested** for the control API: for every route, customer A gets "not found" for B's data. The test finds the routes itself and fails for one that nobody described. Each later route must be added to it |
| 1.9 | Audit log: who added, changed or removed a key, cap or backup list | Security | M | **Built and tested** for gateway keys, provider keys and caps ([decision 14](../decisions/0014-gateway-keys-and-audit-log.md)): each change adds exactly one entry, or fails together with it. The app has its own database user, and Postgres refuses when it tries to change or delete an entry. No entry contains a key. Backup lists follow with their own task. **Open:** the gateway does not check at its start which user it has |
| 1.10 | Limits, because strangers can sign up: size and time of a request, open calls per gateway key, stored keys per user, login attempts | Security | S | One test per limit: just below passes, just above gets a clear error. **Built and tested** for the size and time of a request. **Open:** open calls per gateway key, stored keys per user, login attempts |
| 1.11 | Delete my account | Backend | S | Afterwards no table holds the user's keys, apps, calls or GitHub id, and their sessions and gateway keys stop working |
| 1.12 | Add, replace and remove a provider key; free, or paid with a cap | Backend | S | **Built and tested** ([decision 16](../decisions/0016-provider-keys-keep-their-budget.md)): a paid key without a cap is refused. **Removing a key and adding it again in the same month does not start a new cap**, and past costs stay. No answer ever contains the key, only its last four characters. An error about a wrong request does not repeat what was sent, as FastAPI does by default |
| 1.13 | Database row rules as a second barrier between customers | Security | M | With the workspace condition removed from a query, Postgres still returns no other customer's rows |

## M2. Forwarding to three providers

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 2.1 | Strict request object | Backend | M | **Built and tested:** unknown fields give a clear error that names the field; the incident-2 check passes on the product |
| 2.2 | OpenAI-compatible provider | Backend | S | **Built and tested** with a pretend provider: the unmodified OpenAI library works, streaming or not. An address that is not on our list is never called, and a redirect is not followed |
| 2.3 | Anthropic, both directions | Backend | L | Same, including a full tool-call conversation |
| 2.4 | Gemini, both directions. Before Anthropic, because the owner can record real answers with a free key | Backend | L | **Built and tested** with 18 answers recorded from the real Gemini, with invented text only: the unmodified OpenAI library reads them, including a full tool-call conversation, and thinking is charged |
| 2.5 | Errors in OpenAI's shape | Backend | M | **Built and tested** with a pretend provider: the library raises the right exception for 400, 401, 402, 429 and 5xx, and does not repeat a call that can never succeed |
| 2.6 | Read rate limits from response headers | Backend | S | Test with saved headers; "not known yet" before the first call |
| 2.7 | **Daily check with real providers.** Needs keys with a small limit set at the provider | QA | M | Real, recorded streams pass the tests from the experiment |
| 2.8 | Guide: which fields are supported or lost | Docs | S | A test compares the page with the code's list |
| 2.9 | A comment line every 15 seconds while a provider is silent | Backend | S | A provider that pauses for longer does not break the stream, and OpenAI's library ignores the line |
| 2.10 | `GET /v1/models` | Backend | S | OpenAI's library lists exactly the models that the user has a key and a price for |
| 2.11 | A key marked free works without a price and a cap | Backend | S | **Built and tested** with a pretend provider: such a call succeeds and is recorded, and a key that becomes paid cannot start one. The control API and the guide say that the gateway cannot protect a key wrongly marked free. **Open:** the page says it too (4.1) |

## M3. Spending caps

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 3.1 | Move the ledger into the product | Backend | M | **Built and tested:** all cap tests run against the product, on Postgres. With the database stopped, a call gets 503 and nothing is sent |
| 3.2 | Prices with start dates | Backend | S | A model without a price is refused on a paid key |
| 3.3 | Charge abandoned calls after 15 minutes | Backend | S | The killed-gateway test passes |
| 3.4 | Release the reservation when nothing was sent, or when the provider rejected the call without billing it | Backend | S | Test: provider unreachable, then cap unchanged. The same for each status that the provider's documents say is not billed. Until then both are charged in full |
| 3.5 | Safe input limit for each provider | Backend | M | 1,000 varied texts: the real token count is never above our limit. The texts include tools and output schemas, because a provider can add hidden text for them |
| 3.6 | Compare with the real bill | QA | S | Our total and the provider's usage page differ by less than 1% for one day |
| 3.7 | Failover to a backup provider, by the rules of [decision 11](../decisions/0011-failover.md) | Backend | L | Against pretend providers: one test for each rule. The bill of both providers together stays under their caps |
| 3.8 | One record for every call: app, provider, model, status, delay, tokens and cost. Never the text | Backend | M | **Built and tested** with a pretend provider ([decision 17](../decisions/0017-one-row-per-call.md)): a cancelled app keeps its name and its past costs. Refused and failed calls are recorded too. A planted text is not in a database dump. For every key, the costs in the records equal the spending in its budget |
| 3.9 | Caps start again each calendar month (UTC) | Backend | S | With a clock set by the test: a full cap accepts calls again on the first of the month. A call that runs over midnight counts in the month in which it started. Calls at the same moment as the change cannot pass either cap |

## M4. Web page and dashboard

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 4.1 | Sign in, add a key, choose free or paid | Frontend | L | Browser test of the whole path |
| 4.2 | Cap for paid keys; rate limits for both | Frontend | M | Test: a paid key cannot be saved without a cap |
| 4.3 | Dashboard: spending, calls, errors, delay | Frontend | L | Numbers equal a direct database query |
| 4.4 | Strict content security policy | Security | S | A planted outside script does not run |
| 4.5 | Accessibility | Design | M | Keyboard only works; automatic check finds no serious problem |
| 4.6 | Setup guide for users | Docs | S | **A person who has never seen the project makes a first call within 15 minutes** |
| 4.7 | Cost per app on the dashboard | Frontend | S | The costs of all apps add up to the total, to the last nano-dollar |
| 4.8 | Choose backup providers for a model; see the audit log | Frontend | M | Browser test: the page names the company that will receive the text before the user agrees |
| 4.9 | Delete my account, from the page | Frontend | S | Browser test: the page says what is lost, and asks once more |

## M5. Ready for real load

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 5.1 | Traces, metrics and logs with OpenTelemetry | Platform | M | One call can be followed from start to end, without its text |
| 5.2 | Load test of the full gateway | Platform | M | Under 10 ms added at p99, with encryption and database |
| 5.3 | Find the breaking point | Platform | M | A written number: calls per second for one copy and for one key |
| 5.4 | Break things on purpose | Platform | M | Every row of [failures](../architecture/failures.md) has a passing test |
| 5.5 | Alerts and what to do about them | Platform | S | Each alert is set off once on purpose |

## M6. Kubernetes and AWS

Creating cloud resources costs money, so each step needs the owner's approval.

Docker and Kubernetes run on the **development server**, never on the laptop, which has too
little memory. The load tests of M5 run there too.

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 6.1 | Small containers: not root, no shell | Platform | S | The scan finds no serious known problem |
| 6.2 | Helm chart on a cluster on the development server | Platform | M | One command from an empty cluster to a first call |
| 6.3 | Network rules | Security | S | From inside the gateway, an internal address cannot be reached |
| 6.4 | AWS with Terraform | Platform | L | Created and removed again with one command each; cost written down |
| 6.5 | Update and go back without downtime | Platform | M | Neither breaks a call during a load test, including long streams |
| 6.6 | Restore a backup | Platform | S | Restored on a new database; time written down |
| 6.7 | Signed releases without stored tokens | Security | M | An image that is not signed is refused |
| 6.8 | Practise a leaked key | Security | S | Time from alarm to cancelled key is written down |

## Order of work for the MVP

The numbers above say what belongs together, not what comes first. Providers (M2) need
nothing from login (M1), so two sessions can work at the same time on different folders.
The [rules for parallel sessions](../../AGENTS.md#parallel-sessions) apply.

| Stage | One session | Another session |
|---|---|---|
| **0. Foundation**, one session alone | Backend base: 1.1, 1.2. Then one thin call through the whole system: 2.2, 3.1 | - |
| **1** | *Keys and accounts:* 1.4; 1.3 and 1.6; 1.5, 1.8, 1.9; 1.12; 3.8 and 2.11; rest of 1.10 and 1.11; 1.13 | *Providers:* 2.1, 2.5; 2.4; 2.3; 2.9 and 2.10; 2.6 and 2.8 |
| **Checkpoint 1** | A user added through the control API adds a free and a paid key and calls each pretend provider through the gateway. The planted-key search (1.7) finds nothing | |
| **2** | *Web page:* design direction; then 4.1, 4.2, 4.4; then 4.3, 4.7; then 4.8, 4.9 | *Money and failover:* 3.2, 3.9; then 3.3, 3.4, 3.5; then 3.7 |
| **Checkpoint 2** | The whole path in a browser, 4.5 | |
| **3. Outside proof** | 2.7, 3.6, 4.6. Needs the owner's provider keys and a person who has not seen the project | |

Task 1.10 is split: limits on calls belong to *Providers*, limits on stored keys to *Keys
and accounts*. In stage 1, a semicolon separates pull requests, and only *Keys and accounts*
changes the database. The thin call comes first because working code shows how the parts connect.

## Later

Consumer and enterprise steps, each with its trigger, are in [scaling](../architecture/scaling.md).
