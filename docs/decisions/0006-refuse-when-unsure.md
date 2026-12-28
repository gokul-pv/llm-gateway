# 6. Refuse a call when the cap cannot be checked

- **Date:** 2026-12-28
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted

## Question

The database is down, or the cost is unknown. Do we let the call through?

## Options

| Option | Good | Bad |
|---|---|---|
| **Refuse** | A cap is a promise that holds | A database problem stops all calls |
| Allow | Calls keep working | Spending without a limit at the worst moment |

## Decision and evidence

Refuse, and charge the full reservation when the real cost is unknown. Users come to this product for a cap they can trust.

## What it costs us

The database must be very reliable. Users are sometimes charged in our records for more than the provider billed.

## What would change our mind

Users say that staying available matters more than the cap. Then it could become a setting for each key.
