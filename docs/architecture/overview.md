# Architecture

**Status: the gateway makes complete calls to OpenAI, NVIDIA, Groq, OpenRouter and W&B Inference, tested
only with a pretend provider, and to Gemini, tested with recorded real answers. Login, gateway keys and their audit
log work in the control API, which also serves the web page ([decision 22](../decisions/0022-the-web-page.md)).**

```mermaid
flowchart LR
    B[Browser] -->|session cookie| C[Control API]
    A[Your app] -->|gateway key| G[Gateway]
    C -->|encrypted keys, caps| P[(Postgres)]
    G -->|reserve and settle| P
    C -->|encrypt only| K[Key service]
    G -->|decrypt only| K
    G --> O[OpenAI, NVIDIA, Groq,<br>OpenRouter, W&B Inference]
    G --> M[Gemini]
```

## Two services from one codebase

| | Control API | Gateway |
|---|---|---|
| Used by | People, through the web page | Apps |
| Does | Login, keys, caps, dashboard | Forwards calls |
| Provider keys | Can **encrypt** only | Can **decrypt** only |
| Speed | Normal web speed | Every millisecond counts |
| Scales with | Number of users | Number of open calls |

The split is mainly for security. Login pages and forms are the easiest part to
attack. If someone breaks into the control API, they still cannot read stored
provider keys, because it has no right to decrypt them.

## One call, step by step

1. **Check the gateway key.** Look up its hash. Unknown key: stop.
2. **Read the request once** into a strict object.
3. **Find the provider key.** Decrypt it for this call. With a key service (M6), a copy stays in memory for at most 5 minutes.
4. **Reserve** the most this call can cost. Does not fit under the cap: stop with a clear error.
5. **Translate and send.** The provider's address comes from our own list.
6. **Pass the answer back** piece by piece, translated to OpenAI's format.
7. **Settle:** replace the reservation with the real cost.

If the provider fails before step 6 and the user chose a backup, steps 3 to 5 run once more
for the backup, with a reservation and a record of its own ([rules](../decisions/0011-failover.md),
[details](../decisions/0020-how-failover-works.md)). The header `X-Gateway-Model` says who answered.

Steps 1 to 4 happen before anything costs money.

## How the spending cap holds

> spent + reserved + the most this call can cost ≤ cap

One database statement does both the check and the reservation, so two calls cannot
both take the last of the money. See [`ledger.py`](../../backend/gateway/ledger.py).

- **Most it can cost** = bytes of input × highest input price + output limit × output price.
  We assume a token covers at least one byte, so bytes are a safe upper limit for text
  ([measured](../../experiments/README.md#5-input-tokens) for three open model families).
- **No output limit in the request?** The gateway sets one. Without it there is no worst case.
- **Real cost unknown** (caller left, gateway crashed)? The full reservation is charged.
- **A new month** empties the budget with its first call. A call belongs to the month in which it started.
  [Decision 19](../decisions/0019-prices-months-and-refusals.md) has all the rules.

**The price of safety:** the last part of a cap may stay unused, because a call is
refused when its *worst case* does not fit. In our tests, 80 to 90% of a cap worth
ten calls was used. With a larger cap the unused share is smaller.

**When it does not hold:** wrong prices in our list or entered by the user, charges we do not model (such as
paid provider tools), or the same provider key being used outside the gateway. The
page must say this. A cap set at the provider as well is a good second barrier.

## Main tables

| Table | Holds |
|---|---|
| `users`, `sessions` | GitHub user id, username, name and email; hash of the session token |
| `workspaces` | Owner of everything below. Belongs to one user; teams come [later](scaling.md) |
| `provider_keys` | One per provider: encrypted key, last four characters, free or paid. A removed key keeps its row without the key, so its budget stays ([decision 16](../decisions/0016-provider-keys-keep-their-budget.md)) |
| `gateway_keys` | One per app: its name, a hash, and when it was cancelled. The key is shown once |
| `fallbacks` | The backup a user chose for a model. Never changed, only added |
| `budgets` | Cap, spent and reserved in one month, for each paid key |
| `calls` | One row per call: app, provider, model, status, delay, tokens, reservation and cost ([decision 17](../decisions/0017-one-row-per-call.md)). **Never the prompt or the answer** |
| `prices` | Prices for a million tokens, with the date from which they apply and the source. From [`prices.csv`](../../backend/migrations/prices.csv) |
| `own_prices` | Prices that users entered for models that we do not know. Never changed, only added |
| `own_limits` | Rate limits that users copied from a provider that does not send them. Never changed, only added |
| `audit_log` | Who added, changed or removed a key, cap or backup. Written together with the change. Built for keys, caps, own prices, backups and own limits |
| `deleted_accounts` | A random number and the time of each deletion. The programs cannot read it |

Every table except the prices has a `workspace_id` from the first day. Adding it later would mean
changing every query.

The programs use a database user of their own, with only the rights in
[`rights.py`](../../backend/migrations/rights.py). It can add entries to the audit log, but not change or
delete them ([decision 14](../decisions/0014-gateway-keys-and-audit-log.md)). Postgres shows it only the rows of the
customer that the program names. A function deletes an account ([decision 21](../decisions/0021-accounts.md)).

## Libraries

We use the common Python choice for each job, and write our own only where a test showed why.

| Job | Library |
|---|---|
| Control API | FastAPI |
| Forwarding | Starlette, which FastAPI is built on, and `httpx2` |
| Checking input, provider answers and settings | Pydantic |
| Database | `asyncpg` with plain SQL. The cap depends on one exact statement, so we want to see it |
| Database changes | Alembic |
| Encryption | `cryptography` |
| Tests, format, types, packages | pytest, Ruff, mypy, uv |

**Not used: `pydantic-settings`.** It accepted a misspelled setting name without a word
(tried 2026-12-28), and a misspelled setting must stop the program. A few lines on top of
Pydantic do that.

## Design patterns used, and why

- **Strategy:** every provider has the same few methods (`Provider` in
  [`providers.py`](../../backend/gateway/providers.py)), so the code of a call never asks which provider it is.
- **Adapter:** [`gemini.py`](../../backend/gateway/gemini.py) translates a foreign format to OpenAI's and back.
  Another format would be another file like it.
- **Registry:** `PROVIDERS` is the only list of providers. One entry holds the address and the differences, so
  another OpenAI-compatible provider is one entry, and the same tests run for it.
- **Separate layers:** routes, rules and SQL stay apart (`forward.py`, `calls.py`, `ledger.py`).
- **Reserve and settle:** as with a hotel deposit, hold first and charge the real amount later.

We avoid factories, base classes, plug-in systems and message queues until something needs them.
