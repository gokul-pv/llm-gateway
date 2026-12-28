# 4. Keep budgets in Postgres and leave Redis out at first

- **Date:** 2026-12-28
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted; the cap is proven on Postgres, the speed is not measured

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

Two more database trips per call. We have not measured how long they take.

## What would change our mind

Reserving takes more than 5 ms at p99; or one key needs more than 200 calls per second.
