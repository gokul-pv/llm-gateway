# 14. Gateway keys and an audit log that the programs cannot change

- **Date:** 2026-12-29
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted. Built and tested. [Decision 21](0021-accounts.md) adds the way to delete an account. Since then
  both programs check their database user, and they can read the log

## Question

What does a gateway key look like, and what happens when it is cancelled? How do we write down who
changed what, so that a break-in at the control API cannot erase its traces?

## Options

| Question | Chosen | Not chosen |
|---|---|---|
| Shape of a key | **`llmgw_` and 64 hex digits** (256 random bits): `llmgw_[0-9a-f]{64}` | Random text without a prefix: nobody could tell where a leaked key belongs |
| Cancelling | **The row stays**, with the time. The gateway asks for each call | Deleting the row: the name and past costs would go too |
| Cancelling again | **Succeeds, without a second entry** | An error: a repeated click would look like a failure |
| Where an entry is written | **In the same transaction**, by the code that makes the change | A database trigger: it does not know who is signed in |
| What an entry holds | **Only ids, the action and the time** | The name too: people can paste a key into a name |
| Who protects the log | **Postgres.** The programs' user may add entries, and nothing else. Postgres sets the time | A rule in our code: a break-in goes around it |
| Who makes that user | **A person**, once. Our `rights` command then gives it the rights | A database change: see below |

## Decision and evidence

**The user is not made in a database change.** Users belong to the
[whole server](https://www.postgresql.org/docs/18/database-roles.html), not to one database. A change
that makes one would collide with a second database on the same server, and undoing it could remove a
user that something else needs. The rights belong to one database, so our command can set them safely.
It first takes everything away, so a right that is no longer on the list does not stay.

**Deleting a workspace empties its log.** This is how task 1.11 can delete an account. But Postgres
does this with the rights of the table's owner. We tried it: a user without any right to the log
emptied it by deleting the workspace. So the programs may not delete workspaces or users today.

**A mistake must not remove the protection without a word.** The `rights` command refuses a user who can
change the log in another way, and the control API does not start with one: for example the owner, or
someone who may delete workspaces. It does not find every strange setup, such as a user who may make
other users, so give this one no other rights.

We removed each protection in turn, and a test failed each time. The two-customer test finds the routes
itself, and fails when a route is not described in it.

*Outside facts checked on 2026-12-29.*

## What it costs us

- One more step when setting up, and the `rights` command after every database change. Whoever forgets it
  gets errors, not a silent gap.
- **Someone who controls the control API can still add false entries**, and make, cancel or bring back
  keys without an entry. They cannot remove the entries that are there.
- The owner of the tables and the server's administrators can change everything.
- Both programs share one user, so the gateway could also make keys. *Update, 2026-12-31:* the
  gateway now also refuses to start as a user who can change the audit log.
- A secret scanner needs our pattern to find a key anywhere. Without it, gitleaks 8.30.1 found a key next
  to a name such as `api_key`, but not one that stood alone (tried 2026-12-29).
- A call that already runs when its key is cancelled is finished.

## What would change our mind

Task 1.11 needs a way to delete an account. The right to delete workspaces would let a broken-in control
API empty logs, one whole account at a time, and today's check at startup refuses it. Another way is a separate user that only does this. Decide it
there.
