# 7. Encrypt each provider key with its own data key

- **Date:** 2026-12-28
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Replaced by [26](0026-kms-opens-the-key-once.md) before it was built

## Question

How do we store provider keys so that a stolen database is not enough?

## Options

| Option | Good | Bad |
|---|---|---|
| One key from an environment variable | Simple | One leak opens everything; hard to replace |
| **Envelope encryption with a cloud key service** | Master key never leaves the service; use is logged | One extra call, softened by a 5-minute memory copy |
| HashiCorp Vault | Works in any cloud | Another important system to run |

## Decision and evidence

Envelope encryption behind a small interface, with AWS KMS first. AWS could also encrypt the provider key directly, since it accepts [up to 4,096 bytes](https://docs.aws.amazon.com/kms/latest/APIReference/API_Encrypt.html) (checked 2026-12-28). Envelope encryption works the same way with other clouds and on a laptop.

## What it costs us

If the key service is down for more than 5 minutes, calls stop. A removed key can work for up to 5 minutes unless gateways are told at once.

## What would change our mind

The first deployment outside AWS shows that the interface does not fit.
