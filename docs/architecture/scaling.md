# Growing: consumers and enterprises

We do not build for scale we do not have. Each change below has a **trigger**: a
number we can measure. The trigger values are first estimates, to be corrected by
the load tests in M5.

## More users (consumer scale)

| Change | Trigger | Why not now |
|---|---|---|
| More gateway copies, added automatically | CPU above 60%, or open streams near the limit | Built in from M6; the gateway keeps no state |
| `aiohttp` or a compiled gateway for the busiest path | Gateway CPU is a real part of the cost | `aiohttp` used about a third less CPU in our test, but its slowest streams were slower |
| Budgets in Redis, copied to Postgres | Reserving takes over 5 ms at p99 on the development server, or in production | Two sources of truth about money is a serious cost |
| `calls` split by month, old data in object storage | Table above 100 million rows | One table is easier |
| Several regions | Users far away see over 100 ms extra | Budgets must then be divided between regions |
| Abuse protection and sign-up limits | Opening to the public | Invitation only at first |

**One busy key will be a limit at some point.** All calls on one key update the same
budget row, and they queue for it. On a laptop this was not a problem up to 200 calls per
second, and the most we reached was about 5,200 ([measurement](../../experiments/README.md#2-spending-cap)). More gateway copies do not help. The first answer
is to split a budget into several parts; the second is Redis.

**Capacity.** In our test, a stream of 20 pieces used about 3.5 ms of CPU, so one process
could handle at most a few hundred such streams per second. Longer answers cost more.

## Bigger customers (enterprise scale)

| Change | Trigger |
|---|---|
| Teams, roles and caps per team | First customer with more than one user |
| Company login (SAML or OIDC) and automatic user removal (SCIM) | First customer that asks |
| Customer's own encryption key | A customer's security review requires it |
| Audit log export | Same |
| Installation in the customer's own cloud | Same. The Helm chart from M6 is the base |
| SOC 2 report | A deal depends on it; it takes months, so decide early |

`workspace_id` everywhere, the audit log and the replaceable key service exist from
the MVP, because these are expensive to add later.
