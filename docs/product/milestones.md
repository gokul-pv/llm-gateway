# Milestones and tasks

The **MVP is M1 to M4**. M5 and M6 make it ready for real use. Every task has a check
that can pass or fail. Size: S is up to a day, M a few days, L about a week, for one
person. Sizes are guesses. "Role" is who would do it in a team.

A milestone is finished when its checks pass in CI, its documents are updated and the
[threat model](../security/threat-model.md) shows what is now built.

## M0. Foundation and proof

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 0.1 | Plan, decisions, threat model | Architect | M | Done: this folder |
| 0.2 | Experiments: delay, cap, compatibility, security | Backend | M | Done: `uv run pytest` passes |
| 0.3 | Run the cap tests on Postgres | Backend | S | Done 2026-12-28: `REQUIRE_POSTGRES=1 uv run pytest experiments/cap` passes |
| 0.4 | Measure the delay of reserving in Postgres | Backend | S | Done on a laptop 2026-12-28: [raw results](../../experiments/cap/speed.json) saved, decision 4 updated |
| 0.5 | GitHub repository with CI and branch protection | Platform | S | A pull request with a failing test cannot be merged, even by the owner |
| 0.6 | Prove the secret scan | Security | S | A commit with a planted fake key is blocked on the laptop (done 2026-12-28) and in CI |
| 0.7 | Repeat 0.4 on the development server | Platform | S | Raw results saved; decision 4 says whether 5 ms at p99 holds |

## M1. Login and safe keys

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 1.1 | Control API with settings that stop startup when wrong | Backend | S | Test: a wrong setting ends the program |
| 1.2 | Tables and migrations | Backend | M | Up, down and up again works on an empty and on a filled database |
| 1.3 | GitHub login and sessions | Backend | M | Tests: wrong `state` is refused; an ended session stops working at once |
| 1.4 | Encrypt provider keys | Security | L | Test: a key moved to another owner does not decrypt; control API has no right to decrypt |
| 1.5 | Gateway keys: one per app, with a name; shown once and stored as a hash | Backend | S | Test: the key is not in a database dump |
| 1.6 | Login needed on every route by default | Security | S | A test lists all routes and fails if a new one is public |
| 1.7 | Planted-key search | Security | S | A fake key goes through every route, including errors; a search of logs, traces and a database dump finds nothing |
| 1.8 | Two customers kept apart | Security | M | For every route: customer A gets "not found" for B's data |
| 1.9 | Audit log: who added, changed or removed a key, cap or backup list | Security | M | Each such change adds exactly one entry, or fails together with it. The app's database user cannot change or delete an entry. No entry contains a key |

## M2. Forwarding to three providers

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 2.1 | Strict request object | Backend | M | Unknown fields give a clear error; the incident-2 check passes on the product |
| 2.2 | OpenAI-compatible provider | Backend | S | The unmodified OpenAI library works, streaming or not |
| 2.3 | Anthropic, both directions | Backend | L | Same, including a full tool-call conversation |
| 2.4 | Gemini, both directions | Backend | L | Same |
| 2.5 | Errors in OpenAI's shape | Backend | M | The library raises the right exception for 400, 401, 402, 429 and 5xx |
| 2.6 | Read rate limits from response headers | Backend | S | Test with saved headers; "not known yet" before the first call |
| 2.7 | **Daily check with real providers.** Needs keys with a small limit set at the provider | QA | M | Real, recorded streams pass the tests from the experiment |
| 2.8 | Guide: which fields are supported or lost | Docs | S | A test compares the page with the code's list |

## M3. Spending caps

| # | Task | Role | Size | Check |
|---|---|---|---|---|
| 3.1 | Move the ledger into the product | Backend | M | All cap tests run against the product, on Postgres |
| 3.2 | Prices with start dates | Backend | S | A model without a price is refused on a paid key |
| 3.3 | Charge abandoned calls after 15 minutes | Backend | S | The killed-gateway test passes |
| 3.4 | Release the reservation when nothing was sent | Backend | S | Test: provider unreachable, then cap unchanged |
| 3.5 | Safe input limit for each provider | Backend | M | 1,000 varied texts: the real token count is never above our limit |
| 3.6 | Compare with the real bill | QA | S | Our total and the provider's usage page differ by less than 1% for one day |
| 3.7 | Failover to a backup provider, by the rules of [decision 11](../decisions/0011-failover.md) | Backend | L | Against pretend providers: one test for each rule. The bill of both providers together stays under their caps |
| 3.8 | Save the app with every call | Backend | S | A deleted app keeps its name and its past costs |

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

## Later

Consumer and enterprise steps, each with its trigger, are in [scaling](../architecture/scaling.md).
