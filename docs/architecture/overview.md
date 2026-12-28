# Architecture

**Status: design. Only the experiments exist today.**

```mermaid
flowchart LR
    B[Browser] -->|session cookie| C[Control API]
    A[Your app] -->|gateway key| G[Gateway]
    C -->|encrypted keys, caps| P[(Postgres)]
    G -->|reserve and settle| P
    C -->|encrypt only| K[Key service]
    G -->|decrypt only| K
    G --> O[OpenAI-compatible]
    G --> N[Anthropic]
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
3. **Find the provider key.** Decrypt it, or use the copy in memory (at most 5 minutes old).
4. **Reserve** the most this call can cost. Does not fit under the cap: stop with a clear error.
5. **Translate and send.** The provider's address comes from our own list.
6. **Pass the answer back** piece by piece, translated to OpenAI's format.
7. **Settle:** replace the reservation with the real cost.

If the provider fails before step 6 and the user chose a backup, steps 3 to 5 run once more
for the backup, with a reservation of its own ([rules](../decisions/0011-failover.md)).

Steps 1 to 4 happen before anything costs money.

## How the spending cap holds

> spent + reserved + the most this call can cost ≤ cap

One database statement does both the check and the reservation, so two calls cannot
both take the last of the money. See [`ledger.py`](../../experiments/cap/ledger.py).

- **Most it can cost** = bytes of input × input price + output limit × output price.
  We assume a token covers at least one byte, so bytes are a safe upper limit for text.
- **No output limit in the request?** The gateway sets one. Without it there is no worst case.
- **Real cost unknown** (caller left, gateway crashed)? The full reservation is charged.

**The price of safety:** the last part of a cap may stay unused, because a call is
refused when its *worst case* does not fit. In our tests, 80 to 90% of a cap worth
ten calls was used. With a larger cap the unused share is smaller.

**When it does not hold:** wrong prices in our list, charges we do not model (such as
paid provider tools), or the same provider key being used outside the gateway. The
page must say this. A cap set at the provider as well is a good second barrier.

## Main tables

| Table | Holds |
|---|---|
| `users`, `sessions` | GitHub user id; hash of the session token |
| `workspaces` | Owner of everything below. Belongs to one user; teams come [later](scaling.md) |
| `provider_keys` | Encrypted key, last four characters, free or paid |
| `gateway_keys` | One per app: its name and a hash. The key is shown once |
| `fallbacks` | The backup a user chose for a model |
| `budgets`, `reservations` | Cap, spent, reserved; one row per open call |
| `calls` | App, provider, each try, time, model, tokens, cost, delay. **Never the prompt or the answer** |
| `prices` | Price and the date from which it applies |
| `audit_log` | Who added, changed or removed a key, cap or backup. Written together with the change; the app can add entries but not change them |

Every table has a `workspace_id` from the first day. Adding it later would mean
changing every query.

## Design patterns used, and why

- **Adapter:** one small class per provider, so a new provider does not touch the rest.
- **Ports:** the key service and the ledger sit behind small interfaces. That keeps us free to change cloud.
- **Reserve and settle:** as with a hotel deposit, hold first and charge the real amount later.

We avoid plug-in systems and message queues until something needs them.
