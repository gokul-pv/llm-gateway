# 11. Switch to another provider only when the user allowed it

- **Date:** 2026-12-28
- **Decided by:** Human (project owner) asked for failover; the agent chose the rules
- **Status:** Accepted. Built; [decision 20](0020-how-failover-works.md) has the details, and allows one backup for each model instead of a list

## Question

A provider fails. When may the gateway send the same call to another one?

## Options

| Option | Good | Bad |
|---|---|---|
| Never | Simple; no surprises | An outage at the provider stops the app |
| Always, to any provider the user has a key for | Fewest failed calls | Text goes to a company the user did not choose for it; another model answers, perhaps at a higher price |
| **Only along a list the user made** | The user decides about data, model and price | Works only for those who set it up |

## Decision and evidence

The user gives a model an ordered list of backups. The list is empty at first. The rules:

1. **Only before the first piece of the answer.** After that, the caller already has part of it.
2. **Only for problems at the provider:** no connection, too slow to start, "too many requests" (429) or a server error (5xx). A wrong request, a rejected key or a full cap goes back to the caller, because switching would hide it.
3. **Each try has its own reservation** under the cap of the key it uses. If the first provider may have billed us, its reservation is charged too.
4. **At most two providers per call,** so the caller does not wait for a long list.
5. **The answer says who gave it,** in a response header, and the call record keeps both tries.

This rests on reasoning, not on a test. Rule 3 follows from [the spending cap design](0004-postgres-before-redis.md).

## What it costs us

One call can be paid twice, when the first provider billed it and then failed. Both stay under their caps.

## What would change our mind

Users need more than two providers per call; or a provider that is down slows down many calls. Then we skip a failing provider for a short time.
