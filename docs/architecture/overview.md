# Architecture

**Status: the gateway makes complete calls to all six providers. All but OpenAI are tested with recorded real
answers. Login, gateway keys and their audit log work in the control API, which also serves the web page
([decision 22](../decisions/0022-the-web-page.md)). Each program gets its half of the key pair as a setting. The
gateway's half can be locked by AWS KMS, Amazon's key service; tested with a pretend one only.**

```mermaid
flowchart LR
    B[Browser] -->|session cookie| C[Control API]
    A[Your app] -->|gateway key| G[Gateway]
    C -->|encrypted keys, caps| P[(Postgres)]
    G -->|reserve and settle| P
    G -->|once, at the start| K[AWS KMS, only on AWS]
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

## Which key does what

Four kinds of keys, and each opens only one thing:

| Key | Who has it | What it is for |
|---|---|---|
| **Provider key**, such as Groq's `gsk_...` | You type it into the page once. Stored locked | Pays for calls at the provider |
| **Encryption key**, `public-...` | Control API | Locks provider keys. It cannot open them, so it is no secret |
| **Decryption key** | Gateway only | Opens provider keys. The most important secret. On AWS its setting is locked, and KMS opens it when the gateway starts ([why](../decisions/0026-kms-opens-the-key-once.md)) |
| **Gateway key**, `llmgw_...` | Your app | Lets the app call the gateway. We store only its hash |

An example: Ann adds her Groq key, and her app "chatbot" makes one call.

```mermaid
sequenceDiagram
    actor Ann
    participant C as Control API, port 8001
    participant P as Postgres
    participant App as Ann's chatbot
    participant G as Gateway, port 8002
    participant Q as Groq

    Note over Ann,P: Once, on the web page
    Ann->>C: My Groq key is gsk_123
    C->>C: Lock it with the encryption key
    C->>P: Store the locked key
    Ann->>C: Make a gateway key for "chatbot"
    C->>P: Store only the hash of llmgw_abc
    C-->>Ann: llmgw_abc, shown this one time
    Ann->>App: Put llmgw_abc into its settings

    Note over App,Q: For every call
    App->>G: llmgw_abc, model groq/openai/gpt-oss-20b, "Hello"
    G->>P: Whose hash is this?
    P-->>G: Ann's chatbot
    G->>P: Ann's locked Groq key and the price
    P-->>G: The locked key
    G->>G: Open it with the decryption key
    G->>P: Reserve the most this call can cost
    G->>Q: gsk_123, model openai/gpt-oss-20b, "Hello"
    Q-->>G: The answer and its number of tokens
    G-->>App: The answer
    G->>P: Settle with the real cost
```

What somebody gets who steals:

| Stolen | Result |
|---|---|
| The gateway key | Can make calls up to the cap until Ann cancels it. Never sees the Groq key |
| The database | Locked provider keys and hashes, which cannot be used. But also names, email addresses and costs |
| The control API with its settings | Cannot open stored provider keys. Could catch keys that are typed in from then on |
| The database **and** the decryption key | All provider keys. So they must never be kept in the same place |
| The database and the **locked** decryption key | Nothing more than the database alone, without the right to use the key in KMS |

If the decryption key is lost, nobody can open the stored provider keys. Everyone has to enter them again.

## One call, step by step

1. **Check the gateway key.** Look up its hash. Unknown key: stop.
2. **Read the request once** into a strict object.
3. **Find the provider key.** Decrypt it for this call, and do not keep it.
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
| Numbers and traces, off by default | `prometheus-client` and OpenTelemetry, by hand in [`watch.py`](../../backend/gateway/watch.py) and not automatic ([decision 25](../decisions/0025-telemetry.md)) |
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
- **Null object:** `Watch` in [`watch.py`](../../backend/gateway/watch.py) does nothing, and stands in while telemetry
  is off. So the code of a call never asks whether it is on.
- **Reserve and settle:** as with a hotel deposit, hold first and charge the real amount later.

We avoid factories, base classes, plug-in systems and message queues until something needs them.
