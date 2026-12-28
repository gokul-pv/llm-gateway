# 4. Keep budgets in Postgres and leave Redis out at first

- **Date:** 2026-12-28
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted, **but not yet proven on Postgres**

## Question

Where do we keep spending caps, which must be exact even with many calls at once?

## Options

| Option | Good | Bad |
|---|---|---|
| **Postgres only** | One source of truth; survives crashes | A busy key makes calls queue |
| Redis, copied to Postgres | Very fast | Can lose recent data; two versions of the truth |
| Memory of each gateway copy | Fastest | Copies do not know about each other, so the cap breaks |

## Decision and evidence

Postgres. The reserve-and-settle rules passed [every cap test](../../experiments/README.md#2-spending-cap) with four gateway processes, including a killed gateway.

**Those runs used SQLite**, because the agent's restricted environment could not start Postgres. The Postgres version is written and has the same tests, but they have not run yet.

## What it costs us

Two more database trips per call. We have not measured how long they take.

## What would change our mind

The Postgres tests fail; reserving takes more than 5 ms at p99; or one key needs more than 200 calls per second.
