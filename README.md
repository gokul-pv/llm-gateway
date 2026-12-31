# LLM gateway

One OpenAI-compatible address in front of several AI model providers, with encrypted provider keys and **spending caps that hold**.

> **Status: works on one computer, not yet on a server.** Sign-in with GitHub, keys, spending caps,
> backups and the web page are built and tested. Gemini, Groq, NVIDIA, OpenRouter and W&B Inference are
> tested with recorded real answers; OpenAI only with a pretend provider. One person has signed in with the
> real GitHub and made a first real call. **Not proven yet:** our costs against a provider's real bill, a
> server on the internet, and heavy load. Do not use it for real.

## The problem

Teams that use several AI providers end up with keys in many places, a different format
for each provider, and a bill they see too late. A gateway solves this, but it also
becomes the one place that holds every key. So it has to be safe first.

## What the experiments showed

| Question | Result | Still open |
|---|---|---|
| Is Python fast enough? | Forwarding added about 1 ms at the median and 1 to 3 ms at p99. Reserving in Postgres added about 1 ms more, but 3 to 11 ms at p99 | The slowest database calls, encryption and real network |
| Can the cap be broken? | No, in every scenario we tried. An existing gateway let through 3 to 5 times its cap | A real provider's bill |
| Can OpenAI's own library read other providers' streams? | Yes, for our hand-written examples and for recorded answers of the real Gemini | Live calls |
| Do our fixes stop attacks that hit a real gateway? | Yes, in 5 of 5 small demos | Build them into the product |

Methods, limits and one instructive mistake: [experiments](experiments/README.md).

## Try it

You need [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
```

Without PostgreSQL this skips about two thirds of the tests, also those of the spending cap. With
PostgreSQL, Node 24 and pnpm installed, `make setup build test` runs them. `make` lists all commands. More in the [setup guide](docs/guides/setup.md).

## Documents

| If you want to know | Read |
|---|---|
| What it does and does not do | [Scope and targets](docs/product/scope.md) |
| What comes next | [Milestones and tasks](docs/product/milestones.md) |
| How it works | [Architecture](docs/architecture/overview.md), [failures](docs/architecture/failures.md), [scaling](docs/architecture/scaling.md) |
| Why it is built this way | [Decisions](docs/decisions/README.md), [what we learned from glc](docs/architecture/lessons-from-glc.md) |
| How keys are protected | [Threat model](docs/security/threat-model.md), [lessons from incidents](docs/security/lessons-from-incidents.md) |
| How to help | [Contributing](CONTRIBUTING.md), [rules for coding agents](AGENTS.md), [reporting a security problem](SECURITY.md) |

Licence: [MIT](LICENSE).
