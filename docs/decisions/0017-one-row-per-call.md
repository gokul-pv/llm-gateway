# 17. The reservation and the record of a call are one row

- **Date:** 2026-12-29
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted. Built and tested against a pretend provider

## Question

The dashboard needs a record of every call: app, provider, model, status, delay, tokens and cost. The
costs in the records and the spending in the budget must be equal to the last nano-dollar. Where does the
record live, what happens when it cannot be written, and how does a call without a cap fit in?

## Options

| Question | Chosen | Not chosen |
|---|---|---|
| Where | **The table `reservations` becomes `calls`** and gets the missing columns | A second table: two rows for each paid call, and two places for one cost |
| Refused calls | **One row with cost zero**, written when the call is refused | Only a line in the log: the dashboard could not count them |
| Free keys | **One row before the call is sent**, with a reservation of zero | Writing it afterwards: a call could then be sent and leave no trace |
| The record cannot be completed at the end | **The app still gets its answer.** The row stays open, and its reservation counts against the cap | Holding the answer back: it is paid for, and the app would ask and pay again |
| The name of the model | **Kept if we have a price for it, or if the provider answered it** | Always: the caller writes it, so it could hold a text or a key |

## Decision and evidence

**One statement changes the record and the budget.** So they cannot disagree. After each group of gateway
tests we compare them for every key: the costs with what is spent, and the open rows with what is reserved.
This includes callers who leave, a killed gateway and a database that stops in the middle.

**Nothing is sent without a row.** For a paid key the row is the reservation. For a free key it is
written only while the key is still marked free. If somebody is changing that at this moment, the call
waits for the change. If the key is now paid, the call gets 409 `provider_key_changed` and nothing is
sent. OpenAI's library then tries again by itself, and that call needs a price and room under the cap. A
free call that was already running stays free.

**The real cost counts in full, also above the reservation.** It is charged and visible in the record. It
can take the spending over the cap, because the provider has already billed it. The next call is refused.

**No text and no key.** The row has numbers, ids, our own name of the provider, and the model's name under the
rule above. A test plants a text in every place of a request that can hold one, and searches the whole database.

**A call and a change of its cap do not block each other.** A record belongs to the provider key, so
Postgres locks that row too when a call starts, after the budget. The control API locked them in the other
order, and one of the two failed. It now uses a weaker lock, and a test holds both at that point.

We broke 29 protections one by one, and a test failed for each. Two were missed at first: settling a call
twice, and a free key that is removed at the last moment. The product was right, but no test said so.

## What it costs us

- **The table grows by one row for each call, and nobody deletes old ones yet.** We measured 270 to 430 bytes
  for each row with its indexes, so a million calls take up to about half a gigabyte. Refused calls count too,
  and we limit only how many of them run at the same time.
- A row without a status is a call that is still running, or one that was never completed. Task 3.3 closes those.
- If the database fails at the end of a call, the record has no real cost. The log has it, with the id of the
  call. If it was higher than the reservation, a person has to correct it.
- **Not recorded:** a call without a valid gateway key, because we do not know whose it is, and a refused call
  while the database is down.
- A failed call to a free key has no model's name if we have no price for that model.
- The status is what the app got. A caller who left has 499, which is not an official status. In a
  stream, the app has already seen 200 when the record says 502.
- The delay runs until the answer is ready, or until the first piece of a stream. Since database change 0015 a
  second number says when the last piece was sent. Older calls do not have it. After a switch to a backup, both
  begin when the app asked, so they include the first try.
- Undoing database change 0006 deletes the records of refused calls, and of free calls whose key never had a cap.

## What would change our mind

A table so large that reserving gets slower, or a dashboard that is too slow. Then old rows can move to
sums for each day. Failover (task 3.7) sends one call to two providers, and has to decide whether that is two rows.
