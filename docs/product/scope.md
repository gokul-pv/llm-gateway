# Scope and targets

## The product in one paragraph

Teams use several AI model providers, each with its own keys, prices and limits.
This gateway gives them **one address that speaks OpenAI's format**. Users sign in
with GitHub and add their provider keys once. Their apps then use a gateway key,
never the provider's. The gateway translates between formats, keeps the provider
keys encrypted, and stops paid calls **before** they pass a spending cap.

## What the first version (MVP) does

1. **Sign in** with GitHub. Anyone with a GitHub account can.
2. **Add a provider key:** OpenAI, Gemini, NVIDIA, Groq, OpenRouter or W&B Inference. An app can use any of
   their models. For a model that we do not know, the user
   enters its price ([decision 18](../decisions/0018-providers-in-the-first-release.md)).
3. **Mark it free or paid.** Free: the page shows its rate limits. Paid: the page
   also asks for a monthly spending cap. The owner chose a month because provider bills
   are usually monthly. It starts again on the first day of each month, in UTC.
4. **Create a gateway key** for an app.
5. **Call** `POST /v1/chat/completions` and `GET /v1/models` with any OpenAI library, with or without streaming and tool calls.
6. **See a dashboard:** spending against the cap, cost per app, calls, errors, delay and rate limits.
7. **Choose a backup provider** for a model. If the first one fails before it answers, the
   gateway tries the backup ([rules](../decisions/0011-failover.md)).
8. **See who changed what:** every change to a key, cap or backup is kept in an audit log.
9. **Delete the account** and everything stored for it.

## Where rate limits come from

Limits depend on the account and change over time, so we never copy a table of
them into the code.

| Provider | Source |
|---|---|
| OpenAI | `x-ratelimit-*` response headers ([docs](https://developers.openai.com/api/docs/guides/rate-limits)) |
| Gemini | Google points to AI Studio, and limits belong to a project, not a key ([docs](https://aistudio.google.com/docs/rate-limits)). The page links to [AI Studio](https://aistudio.google.com/rate-limit). People can copy them into the page, which compares them with our own count |

Before the first call there is nothing to show, so the page says "not known yet".
*(Checked 2026-12-28.)*

## What it does not do

- No voice or chat channels such as Slack. The project we studied has them; they are a different product.
- No model hosting, training or prompt management.
- No Gemini or other format **for apps**. Apps always use OpenAI's.
- No Anthropic, Cerebras or embeddings in the first version.
- No images or audio at first. We cannot yet calculate a safe upper limit for their cost.
- No answer caching at first. It risks showing one user's answer to another.
- No teams at first. Each user has their own workspace.
- No billing. Users pay their providers directly.
- No cap per app at first. Caps belong to provider keys; the cost of each app is only shown.

## Targets

Each target is checked by something outside this project.

| Target | Outside check | Status |
|---|---|---|
| Adds under **10 ms** at the 99th percentile (99 of 100 calls are faster) | Raw load-test output | **Partly.** Forwarding alone added about 1 ms at the median and under 6 ms at p99 in every run. Reserving in Postgres added about 1 ms more at the median, but 3 to 11 ms at p99 on a laptop. Encryption and real network are not included. **Not yet safe to promise.** Full check: M5 |
| Provider's bill never passes the cap (text calls) | The provider's own bill | **Passed against a pretend provider** that keeps its own bill, on SQLite and Postgres. Real bill: M3 |
| OpenAI's library works with only the address and key changed | The unmodified library | **Passed** on example streams. Real providers: M2 |
| Our chunks match OpenAI's format | OpenAI's published definition | **Passed** for streaming chunks. Other responses: M2 |
| A planted fake key never appears in a log, error, trace or database dump | Text search over all of them | M1, then every CI run |
| 99.9% of calls are not failed by the gateway itself | Outside monitor over 30 days | M6 |
| A newcomer gets it running in 15 minutes from the guide | A person who has not seen it | M4 |

The 10 ms target was the agent's starting guess. Forwarding with the chosen client added
1 to 3 ms at p99, so we thought about 5 ms. The database measurement speaks against that:
its slowest calls alone took 3 to 11 ms on a laptop. We keep 10 ms until task M0.7 repeats
this on the development server.
