# 16. A removed provider key keeps its row, its cap and its costs

- **Date:** 2026-12-29
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted. Built and tested

## Question

A user removes a provider key and adds one again. How do we make sure that this does not start a new
cap, and what happens to a call that is running at that moment? Until now the tables deleted the
budget and all reservations together with the key.

## Options

| Question | Chosen | Not chosen |
|---|---|---|
| Removing | **Empty the encrypted key and keep the row.** No encrypted key means: removed | Deleting the row and moving the budget to the workspace: changes the statement that holds the cap |
| | | A separate `removed_at`: two marks that could disagree. The audit log has the time |
| Adding the same provider again | **The old row comes back to life**, with its old budget and a new cap amount | A new row: a new cap from zero |
| A call that is running | **It finishes with the old key and is charged** to the same budget | Stopping it: the provider may bill it anyway |
| Free or paid | **A mark on the key, always said by the user.** A free key's old budget waits | No budget means free: a forgotten cap would then remove the limit |
| Names of the providers | **The control API reads the gateway's own list** of addresses | A second list and a test that compares them |
| How the control API gets its half of the key pair | **A setting with the prefix `public-`** | The bare value: both halves have the same length, so nobody would notice a swap |

## Decision and evidence

**The key is the only thing that goes.** The budget and the reservations hang on the row of the key, so
they stay without any change to them. One row per workspace and provider was already a rule of the
table. Tests at the real gateway try to get a second budget by removing and adding, by going from paid
to free and back, by both together, and by replacing the key. Each time the full cap still refuses the call.

**Postgres enforces it too.** The programs' database user may not delete provider keys, budgets or
reservations, and may not move one to somebody else.

**Nobody gets the key back.** It is locked as soon as the request is read. For a replacement, we first look
up which provider it is for. An answer has only the last four characters. A test puts a planted key into every field of
every route, and searches the answers, the server's log and the whole database for it.

**Each change writes one entry in the same transaction:** added, replaced, removed, or cap changed. The
last one is also used for a change between free and paid. A request that changes nothing writes nothing.

We broke 27 protections one by one, and a test failed for each. One was missed at first: a request
without both "free" and the cap. The product refused it, but no test said so. Now one does.

## What it costs us

- **Free keys cannot make calls yet** (task 2.11). The answer to adding one says so, and so does the gateway.
- A cap was a total when this was written. Since task 3.9 it starts again each month ([decision 19](0019-prices-months-and-refusals.md)).
- **The owner of an account can always raise the cap.** It protects against mistakes and stolen gateway
  keys, not against the owner. Entries have no amounts, so the log says that a cap changed, but not to what.
- A call that looked up the key just before the removal can still be sent just after it.
- Postgres can keep the old, encrypted value in its files until it cleans up, and backups keep it longer.
  Whoever removes a key because it leaked must cancel it at the provider.
- The control API loads the gateway's file with the provider list, and whatever that file loads. It holds no secret.
- Both programs share one database user, and the ledger must be able to write down spending. So someone who
  controls either program could change keys and caps, and also set the spending back to zero.
- The control API cannot check that its half fits the gateway's. If it does not, each call gets 424 and
  "please add it again".
- Undoing database change 0005 keeps the costs. A removed key then looks like one that cannot be read, and
  a free key counts as paid, under its old cap or without one. Neither can pass a cap.

## What would change our mind

More than one key for each provider. Then the budget must hang on something else. Task 1.11 also has to
decide: whoever deletes the account and signs up again starts from zero.
