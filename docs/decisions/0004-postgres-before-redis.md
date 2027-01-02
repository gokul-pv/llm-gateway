# 4. Keep budgets in Postgres and leave Redis out at first

- **Date:** 2026-12-28
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted; the cap is proven on Postgres. Speed: 5 ms at p99 holds for many keys, and for one key up to about 200 calls per second

## Question

Where do we keep spending caps, which must be exact even with many calls at once?

## Options

| Option | Good | Bad |
|---|---|---|
| **Postgres only** | One source of truth; survives crashes | A busy key makes calls queue |
| Redis, copied to Postgres | Very fast | Can lose recent data; two versions of the truth |
| Memory of each gateway copy | Fastest | Copies do not know about each other, so the cap breaks |

## Decision and evidence

Postgres. The reserve-and-settle rules passed [every cap test](../../experiments/README.md#2-spending-cap) on Postgres 18, on 2026-12-28. Most tests used four gateway processes, and one killed the gateway in the middle of calls.

The project owner ran the Postgres tests, because the agent's restricted environment could not start Postgres. This shows that the rules are correct. It does not show that they are fast.

## What it costs us

Two more database trips per call. The caller waits for the first one, the reservation.
[Measured on a laptop](../../experiments/README.md#2-spending-cap) on 2026-12-28:

- **Usually about 1 ms.**
- **The slowest 1% took 3 to 11 ms at up to 200 calls per second,** and changed a lot between runs. This is around our limit of 5 ms, so the question is open.
- One key was not slower than 100 keys, so calls queueing for one budget are not the cause at this load.

**Measured again with the finished product on the development server** on 2027-01-01 (task M0.7, [table](../../experiments/README.md#the-same-in-the-finished-product)):

- **5 ms at p99 holds** in the middle round: 3.9 to 4.2 ms at up to 400 calls per second over many keys, and at up to 200 on one key. Single rounds reached 7.6 ms, and 12 ms inside the
  test cluster.
- **It does not hold for one very busy key:** 34 ms at 400 calls per second. One key can do about 410 in a second, because its calls wait for each other and for the disk.
- So calls queueing for one budget *are* the limit, but only far above the load of today. A slower disk or a database on another machine lowers it.

## What would change our mind

A customer needs more than about 200 calls per second on **one** key. Whether that is worth a second store is the owner's decision; nobody needs it today.

We first also named "more than 200 calls per second on one key". That was a guess, and the measurement did not support it, so we dropped it.
