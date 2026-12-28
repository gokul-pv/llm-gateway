# Scope and targets

## The product in one paragraph

Teams use several AI model providers, each with its own keys, prices and limits.
This gateway gives them **one address that speaks OpenAI's format**. Users sign in
with GitHub and add their provider keys once. Their apps then use a gateway key,
never the provider's. The gateway translates between formats, keeps the provider
keys encrypted, and stops paid calls **before** they pass a spending cap.

## What the first version (MVP) does

1. **Sign in** with GitHub.
2. **Add a provider key:** OpenAI-compatible, Anthropic or Gemini.
3. **Mark it free or paid.** Free: the page shows its rate limits. Paid: the page
   also asks for a spending cap.
4. **Create a gateway key** for an app.
5. **Call** `POST /v1/chat/completions` and `GET /v1/models` with any OpenAI library, with or without streaming and tool calls.
6. **See a dashboard:** spending against the cap, calls, errors, delay and rate limits.

## Where rate limits come from

Limits depend on the account and change over time, so we never copy a table of
them into the code.

| Provider | Source |
|---|---|
| OpenAI | `x-ratelimit-*` response headers ([docs](https://developers.openai.com/api/docs/guides/rate-limits)) |
| Anthropic | `anthropic-ratelimit-*` response headers ([docs](https://platform.claude.com/docs/en/api/rate-limits)) |
| Gemini | Google points to AI Studio, and limits belong to a project, not a key ([docs](https://aistudio.google.com/docs/rate-limits)). The user types them in, and the page links to AI Studio |

Before the first call there is nothing to show, so the page says "not known yet".
*(Checked 2026-12-28.)*

## What it does not do

- No voice or chat channels such as Slack. The project we studied has them; they are a different product.
- No model hosting, training or prompt management.
- No Anthropic or Gemini format **for apps**. Providers may speak any of the three; apps always use OpenAI's.
- No images or audio at first. We cannot yet calculate a safe upper limit for their cost.
- No answer caching at first. It risks showing one user's answer to another.
- No billing. Users pay their providers directly.

## Targets

Each target is checked by something outside this project.

| Target | Outside check | Status |
|---|---|---|
| Adds under **10 ms** at the 99th percentile (99 of 100 calls are faster) | Raw load-test output | **Partly.** Forwarding alone added about 1 ms at the median and under 6 ms at p99 in every run. Database, encryption and real network are not included. Full check: M5 |
| Provider's bill never passes the cap (text calls) | The provider's own bill | **Passed against a pretend provider** that keeps its own bill, using SQLite. Postgres: first run outside the sandbox or in CI. Real bill: M3 |
| OpenAI's library works with only the address and key changed | The unmodified library | **Passed** on example streams. Real providers: M2 |
| Our chunks match OpenAI's format | OpenAI's published definition | **Passed** for streaming chunks. Other responses: M2 |
| A planted fake key never appears in a log, error, trace or database dump | Text search over all of them | M1, then every CI run |
| 99.9% of calls are not failed by the gateway itself | Outside monitor over 30 days | M6 |
| A newcomer gets it running in 15 minutes from the guide | A person who has not seen it | M4 |

The 10 ms target was the agent's starting guess. The experiment says it is realistic
but perhaps **not strict enough**: forwarding with the chosen client added 1 to 3 ms at
p99. Once the database is measured, we should consider 5 ms.
