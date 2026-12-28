# 3. Call providers directly over HTTP

- **Date:** 2026-12-28
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted

## Question

Should the gateway use the providers' Python libraries, LiteLLM, or its own HTTP calls?

## Options

| Option | Good | Bad |
|---|---|---|
| **Direct calls with `httpx2`** | Full control of streams, errors and retries; few dependencies | We maintain the translation |
| Providers' own libraries | They follow API changes | Three more libraries that can see the keys; hidden retries can charge twice |
| LiteLLM as a library | Many providers at once | Two poisoned releases in 2026 |

## Decision and evidence

Direct calls. **Speed did not decide this.** The OpenAI library was only 0.3 to 0.6 ms slower at the median and used about 20 to 30% more CPU. It also kept unknown fields in our test.

The reasons are control and fewer dependencies. Our own translation of Anthropic and Gemini streams was small, and [OpenAI's library read the result](../../experiments/README.md#3-compatibility).

**Why `httpx2`:** the current OpenAI, Anthropic and Google libraries all depend on it, instead of the older `httpx` (checked in their package data on 2026-12-28). `aiohttp` used at least 30% less CPU, but its p99 was worse for streams (3.7 ms against 1.3 ms).

We still use the official libraries **in tests**, as outside judges.

## What it costs us

We must notice API changes ourselves. A daily test against real providers is planned in M2.

## What would change our mind

Translation bugs become common, or CPU cost starts to matter (then `aiohttp`).
