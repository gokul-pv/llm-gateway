# 21. Accounts: deletion, limits, and Postgres as a second barrier

- **Date:** 2026-12-29
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted. Built and tested

## Question

Anyone with a GitHub account can sign up. How do we delete an account when the programs may not delete
anything ([decision 14](0014-gateway-keys-and-audit-log.md))? What may one customer use up? And what stops one
customer from seeing another's rows if a query forgets its condition?

## Options

| Question | Chosen | Not chosen |
|---|---|---|
| Who deletes an account | **A function in the database** that needs a valid session. The programs may call it and still not delete a workspace | The right to delete workspaces: a mistake could then empty every audit log. A second database user: one more password, for the same result |
| What stays | **One line: a random number and the time** | Nothing: whoever breaks in could delete accounts, and with them the log, without a trace |
| Keeping customers apart | **Row rules in Postgres.** A program sees no rows until it names a customer. The gateway names "all" | Only the condition in our queries: one forgotten condition would show another customer's data |
| Running calls | **100 for each customer in each gateway process** | For each app, as first planned: a customer could make more apps. A count in the database: one more query for each call, although the limit protects the process |
| Things a user stores | **500 changes in a day,** counted in the audit log. Cancelling and removing always work | A limit for each kind of thing: four rules in place of one |
| Sign-ins | **Ten in a minute for each address,** kept only in memory | One limit for all: a single attacker could lock everybody out |

## Evidence

- **The rules hold alone.** A copy of the control API loses the customer's condition in every query. The
  test that tries all routes with two customers still passes. Without the rules it fails.
- **They cost almost nothing:** about 0.1 ms for all queries of a call together, measured twice
  against the owner of the tables, whom the rules do not limit ([script](../../experiments/cap/queries.py)).
- **The caps still hold.** All attack tests now run with the programs' own database user.
- **Deleting is quick:** an account with 500,000 calls took 0.3 seconds.
- **Deleting during calls** works. Until 2026-12-31 the two could wait for each other, because they lock the same
  rows in another order. Postgres then stopped one of them (a deadlock): 20 times in 40 deletions with 12 busy
  callers on a busy computer, and one deletion took longer than 5 seconds. Now the deletion first stops
  new calls of this customer with a lock that belongs to no row (an advisory lock), then waits for those that are
  just being settled: no deadlock in 25 deletions, the slowest took 0.06 seconds. If the same user changes a key at
  that moment, Postgres can still stop the deletion. It is then tried again.

## What it costs us

- **Deleting the account starts every cap from zero.** That is not a way around a cap: only the signed-in owner can
  do it, and they could raise the cap as well. An app with a stolen gateway key cannot.
- A call that is running during the deletion goes to its end, but its cost is not written down.
- Backups keep the account until they expire.
- The rules protect against our mistakes. **They do not stop someone who controls a program,** because
  that person can name another customer.
- The gateway names "all customers", so there only its own queries keep them apart. A key that is taken for
  the wrong customer does not open ([decision 12](0012-key-pair.md)).
- With four gateway processes, a customer can have 400 running calls.
- The limit for sign-ins needs the real address. Behind a proxy, the server must be told to trust that proxy.
- A database user who can go around the rules is refused. Both programs check that at the start.

## What would change our mind

One customer who needs more than 100 running calls, or attackers with many addresses. Then the limits belong in
front of our programs, for example at the load balancer.
