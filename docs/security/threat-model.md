# Threat model: the life of a provider key

A provider key can spend its owner's money until someone cancels it. This page
follows one key from the browser to the provider and asks at each step: who could
steal it, and what stops them?

**Status: partly built.** The "Built in" column names the milestone. In the product and tested:
steps 3 and 5, step 7 with the network rule on a test cluster, the encryption of step 4, signing in (with a pretend GitHub), gateway keys, provider keys, the audit log, and step 8. Step 9 in part, see below.

## Step by step

| # | Where the key is | Who could take it | What stops them | Built in |
|---|---|---|---|---|
| 1 | Typed into the web page | A malicious script on the page | Strict content security policy; no outside scripts; field is never filled again ([decision 22](../decisions/0022-the-web-page.md), built and tested in a browser) | M4 |
| 2 | On its way to us | Someone on the network | HTTPS only; key in the request body, never in the address. On AWS, HTTPS ends at CloudFront, and [the rest of the way](../guides/aws.md#what-is-not-as-good-as-it-should-be) is inside AWS | M1 |
| 3 | In the control API's memory | Someone who breaks into it | Encrypted at once and dropped; the service cannot decrypt | M1 |
| 4 | In the database and backups | Someone with a copy, for example through SQL injection | Encrypted; the key that opens them is not in the database | M1 |
| 5 | Swapped between users in the database | Someone who can write to the database | Encryption is tied to the owner's id, so a moved key does not decrypt | M1 |
| 6 | In the gateway's memory | Someone who breaks into the gateway | Each provider key is opened for one call and not kept. The key that opens them all is in memory the whole time; container without a shell, read-only and not root (tested on the [test cluster](../guides/cluster.md)) | M1, M6 |
| 7 | Sent to the provider | Someone who changes the address | Fixed list of addresses; no redirects; network rule on outgoing traffic | M2, M6 |
| 8 | In logs, errors and traces | Anyone who can read logs | Special type that prints as `***`; headers never logged; traces get only fixed words, never an error's text; planted-key search in CI | M1 |
| 9 | After the user deletes it, or the whole account | Someone with an old backup | Removed from the database; backups expire; the page advises cancelling it at the provider | M1 |

**The remaining weak point is step 6.** The gateway must hold the key to use it. Someone
who fully controls a running gateway can read the keys it uses. We can make this
harder, limit how many keys are exposed, and notice it. We cannot make it impossible.

## Other attacks, by type

This uses STRIDE, a common checklist of six kinds of attack.

| Type | Example here | Answer |
|---|---|---|
| Pretending to be someone | Guessing or stealing a gateway key | **Tested:** 256 random bits; shown once and stored as a hash; a cancelled key is refused at the next call. The prefix `llmgw_` helps to find a leaked one |
| | Tricking someone during GitHub login | **Tested:** `state` and PKCE, which [GitHub strongly recommends](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps). Both are tied to the browser that started |
| | Stealing a session | **Tested:** scripts cannot read the cookie; the database has only a hash; a session ends after one day, or at once with a logout |
| | Sending someone to a false page after login | **Tested:** the address after login is fixed |
| Changing data | Another website acting as the user | **Tested:** `SameSite` cookies and an origin check |
| Denying an action | "I did not raise that cap" | **Tested** for keys, caps, own prices and backups: an audit log that the programs' database user can add to but not change ([decision 14](../decisions/0014-gateway-keys-and-audit-log.md)). Someone who controls the control API can add false entries, but not remove any. An entry says that a cap changed, not to what |
| Leaking data | One customer seeing another's data | **Tested:** `workspace_id` in every query of the control API. Postgres checks it a second time with row rules ([decision 21](../decisions/0021-accounts.md)). A test finds all routes, and one customer gets the same "not found" for another's things as for things that do not exist. The same test passes when every query forgets the customer |
| | Prompts in our database | **Tested:** a text planted in every place of a request that can hold one is not in the database. The name of an unknown model is not stored either |
| | Prompts sent to a backup provider the user did not expect | **Tested:** no backup unless this user chose it for this model. The page names the company first, and the user has to agree ([decision 11](../decisions/0011-failover.md)) |
| Getting past a cap | Removing a provider key and adding it again, to start from zero | **Tested:** the budget stays when the key goes, and the programs' database user may not delete either. The same for going from paid to free and back ([decision 16](../decisions/0016-provider-keys-keep-their-budget.md)). Deleting the whole account does start from zero, but only its signed-in owner can do that |
| | Marking a paid key as free, by mistake | **We cannot notice or stop it.** The control API's answer and the [guide](../guides/setup.md#add-a-provider-key) say so, and so does the page. A limit set at the provider is the only protection |
| | Changing a key from free to paid while a call starts | **Tested:** the call waits for the change and is then refused ([decision 17](../decisions/0017-one-row-per-call.md)) |
| Blocking the service | One user sending huge or endless requests, or storing thousands of keys. Anyone with a GitHub account can sign up | **Tested:** limits on the size and time of a request, 100 running calls for each customer in each process, 500 changes a day |
| Gaining rights | Using a route without signing in | **Tested:** every route needs a login unless it is listed as public. A test tries all routes. There are no roles yet |

We ask GitHub for **one scope, `user:email`**, which can only [read email addresses](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps).
A stolen GitHub token from us could not touch anyone's code. We drop the token right after login.
**We store personal data:** GitHub's number for the account, the username, the name and the main email address, only to show who
is signed in. They go with the account ([decision 24](../decisions/0024-name-photo-and-theme.md)). In the database they are not encrypted.

**Sign-ins:** one address may finish ten in a minute, because each makes us ask GitHub once. An attacker with
many addresses can do more. A forged address in `X-Forwarded-For` does not help ([how](../guides/aws.md#who-the-caller-is), **tested**). **Still open:** a stolen session can delete the account. The page asks the user
to type a word first, but that does not stop a thief.

**Step 8 so far:** a test puts a planted key into every field of every route of the control API, and
searches the answers, its log and the database. Another one does the same with the gateway, and with every way in
which a pretend provider repeats the stored key. It found that an answer which is not JSON went to the app unread.
A third one receives real traces and reads the numbers: no text, key, name, id or address is in them
([decision 25](../decisions/0025-telemetry.md)). The numbers have a port of their own without a password, so
on a server only the network keeps strangers away. They show how many calls there are and how they end, for all customers together.

**Step 9 so far:** removing a key empties it in the table at once. Postgres can keep the old, still encrypted
value in its files until it cleans up, and backups keep it longer. Deleting the account removes everything
except a random number and the time.

## Encryption in simple words

**Today** there is a key pair: one half only locks, the other half opens. The control API gets the
half that locks, the gateway the half that opens. The owner's id is part of the lock
([decision 12](../decisions/0012-key-pair.md)). Someone who steals the opening half *and* the
database can read every stored key.

**On AWS** the opening half is itself locked, by a key that never leaves KMS, Amazon's key service. The
gateway asks KMS once, when it starts, and then keeps the opened half in memory
([decision 26](../decisions/0026-kms-opens-the-key-once.md)). **Tested** with a pretend KMS only.

| Someone has | Without KMS | With KMS |
|---|---|---|
| The database and a copy of the gateway's settings, for example from a backup of the cluster | All provider keys | Nothing they can open |
| The right to start a program in our namespace as the gateway, or control over a running gateway | All provider keys | **The same: all provider keys** |

So KMS protects a *stored* copy, not a running gateway. It notes in AWS's log each time that somebody
opens the half, but not which provider key was used. Switching the KMS key off stops new copies of the
gateway; running ones go on until they are stopped.

On a developer's laptop and on a test cluster the half stays an ordinary setting. **The program does
not notice a server that is set up like this.** Real customers' keys need the KMS way.

## Recording real answers

A developer's command sends a real, free key to Gemini, to record answers for our tests
([how it works](../../backend/tests/recordings/README.md)). It asks for the key without showing it
and keeps it in memory only. It sends the key in a header to one fixed address, follows no redirect
and uses no proxy. If the key, or 12 characters of it, comes back in an answer, nothing is written.
**Tested** with a pretend Gemini. The tests replay these answers. **Open:** a person must still read
each recording before it is published, because we remove only the names and numbers whose form we know.

## Attacks through the build

Real gateways were attacked this way twice in 2026; see [cases 6 and 7](lessons-from-incidents.md#6-poisoned-packages-march-2026).

## Not covered

- A user's own infected computer.
- A provider that is itself broken into.
- Dishonest cloud staff.
- Prompt injection. The gateway passes text along and does not act on it.

*Outside facts checked on 2026-12-28.*
