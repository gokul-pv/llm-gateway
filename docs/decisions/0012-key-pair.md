# 12. Lock provider keys with a key pair until there is a cloud key service

- **Date:** 2026-12-28
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted. Built and tested, also with the standard's own test values

## Question

The control API must store provider keys but never read them. [Decision 7](0007-envelope-encryption.md)
needs a cloud key service for that, and we have none before M6. What do we do until then?

## Options

| Option | Good | Bad |
|---|---|---|
| One shared key | Simple | The control API could read everything, and no test could prove otherwise |
| **Key pair: one half locks, the other opens** | The control API cannot read a key, even if someone breaks into it | The half that opens is in the gateway's settings |
| Cloud key service now | Best protection | Costs money and cannot be tested on a laptop |

## Decision and evidence

A key pair with HPKE, a published standard ([RFC 9180](https://www.rfc-editor.org/rfc/rfc9180.html)),
from the `cryptography` library. We write no encryption ourselves. The owner's id and the provider's
name are part of the lock. Tests show that a key moved to another customer or provider does not open,
and that the control API refuses to start with the half that opens.

The [official test values](https://github.com/cfrg/draft-irtf-cfrg-hpke/blob/5f503c564da00b0687b3de75f1dfbdfc4079ad31/test-vectors.json)
that the RFC links to include our exact combination (X25519, HKDF-SHA256, AES-256-GCM), and the
opening half agrees with them (checked 2026-12-28). The locking half picks a new random key for every
message, so its output cannot be compared with a fixed value. A test shows that what it locks, the
checked half opens.

## What it costs us

Whoever has both the gateway's settings and the database can read every key. Changing the key pair
means locking all stored keys again, and there is no tool for that yet.

## What would change our mind

Nothing before M6. Then [decision 26](0026-kms-opens-the-key-once.md) applies, and the service must not hold real customers' keys
without it.
