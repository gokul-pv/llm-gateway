# 26. AWS KMS opens the decryption key once, when the gateway starts

- **Date:** 2026-12-31
- **Decided by:** Human (project owner) chose the way; the agent (Claude) chose the details
- **Status:** Accepted. Built and tested with a pretend KMS; the real one was never asked. Replaces [decision 7](0007-envelope-encryption.md)

## Question

The gateway holds one key that opens all provider keys ([decision 12](0012-key-pair.md)). As an
ordinary setting, a copy of the gateway's settings and of the database is enough to read them all.
How does AWS KMS, Amazon's key service, help?

## Options

| Option | Good | Bad |
|---|---|---|
| Decision 7: each provider key has its own small key, and KMS opens those | AWS's log shows each use. KMS off means everything stops within 5 minutes | KMS becomes part of every call: more delay, more cost, one more thing that can be down. Two ways of storing keys, for AWS and elsewhere |
| **The key pair stays. KMS locks its opening half, and opens it once at the start** | No call depends on KMS. The database is the same everywhere. About 60 lines | Whoever controls a running gateway has the key for everything |
| No KMS | Nothing to build | A stolen backup of the cluster and of the database is enough |

## Decision and evidence

The second one. The locked half is `LLM_GATEWAY_LOCKED_DECRYPTION_KEY`, and `LLM_GATEWAY_KMS_KEY` names
the key at AWS. A gateway accepts this or the plain `LLM_GATEWAY_DECRYPTION_KEY`, never both and never
neither. The control API refuses all three.

- **If KMS refuses, is silent or gives back something else, the gateway does not start.** The message has
  only the kind of the problem, because AWS's own text is not ours to trust.
- **Encryption context:** a text without a secret that is part of the lock
  ([AWS](https://docs.aws.amazon.com/kms/latest/developerguide/encrypt_context.html)). Something else that
  was locked with the same key does not open here.
- **Identity:** only the short-lived one that EKS Pod Identity gives to the pod through an agent on its machine
  ([AWS](https://docs.aws.amazon.com/eks/latest/userguide/pod-id-how-it-works.html)). A stored AWS password is
  ignored, even if there is one.
- **Library: `botocore`,** the lower half of AWS's own Python library. It signs the request and speaks with
  the agent. `boto3` adds only convenience and one more package. Signing the request ourselves would need no package, but
  this is security code that AWS already maintains. botocore is loaded only when a locked key is set.

Tests cover a refusal, another key, another context, a silent KMS, no connection, no identity, and an answer
that is no key. A planted secret is in no error and not in the log of the real program.

*Outside facts checked on 2026-12-31.*

## What it costs us

- **It does not protect against somebody inside a running gateway**, or somebody who may start a pod as the
  gateway. See the table in the [threat model](../security/threat-model.md#encryption-in-simple-words).
- AWS's log shows each start of a gateway, not each use of a provider key.
- A key that is switched off in KMS does not stop the copies that run.
- The plain half exists for a moment where the pair is made.
- One more package of about 17 MB to download. With it loaded, the program took 60 MB instead of 42 (measured once, without calls).
- If the KMS key is deleted, the locked half is lost, and everybody has to enter their provider keys again.

## What would change our mind

A customer who needs to see each use of a key, or wants to switch off their own. Then decision 7 comes back.
