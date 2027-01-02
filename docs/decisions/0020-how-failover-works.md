# 20. How failover works in detail

- **Date:** 2026-12-29
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted. Built and tested against pretend providers

## Question

[Decision 11](0011-failover.md) has the five rules. What do they mean for streams, records and errors?

## Options

| Question | Chosen | Not chosen |
|---|---|---|
| How many backups | **One for each model,** from another provider | An ordered list: a call may use two providers, so nobody would ever reach the third |
| A stream that fails early | **We wait for its first piece,** but at most 15 seconds, and only then answer the app | Answering at the provider's status 200: the app would have a broken stream, and no switch would be possible |
| The record | **Each try is a row of its own.** The second one names the first | One row: two providers, two caps and two costs do not fit into one |
| Both fail | **The app gets the first error,** and its text says why the backup did not help | The second error: the app did not ask for that model |
| The app has left | **No second try** | Trying anyway: it costs money, and nobody reads the answer |
| All connections of this gateway process are in use | **No second try** (added 2027-01-02) | Trying the backup: it needs one of the same connections, so the app would only wait twice as long |
| Which model answered | **The header `X-Gateway-Model`** on every answer | Only the provider's own name inside the answer, which does not say which company it was |

## Evidence

"Too many requests" (429) has two meanings. If the account has no credit left, it is like a full cap, so the
app gets that error and we do not switch.

There is a test for each rule, with OpenAI's own library, streams, a provider that is down, a full cap at the
backup, a field that only the first provider knows, and a database that fails before the switch. We broke 14 of
these protections one by one. One was missed at first, and has a test now.

## What it costs us

- **Slow to notice silence.** A provider that says nothing is given up after 300 seconds, with or without a
  backup. A shorter limit would also stop models that think for a long time, and pay twice for them.
- **A short outage can use up the first cap.** OpenAI, Groq, NVIDIA and W&B do not say that a refused call is free,
  so each one is charged in full ([decision 19](0019-prices-months-and-refusals.md)).
- An app may notice up to 15 seconds later that its stream has begun.
- While a provider is down, each call still tries it first.
- We check only that the backup has the form `provider/model`. If its key or price is missing, the app hears that in
  the error of a failed call.
- The backup can be another kind of model. It may write differently or know fewer fields.

## What would change our mind

The same as in decision 11: a provider that is down and slows down many calls. Then we would skip it for a short time.
