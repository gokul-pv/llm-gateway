# 18. Which providers are in the first release

- **Date:** 2026-12-29
- **Decided by:** Human (project owner) chose the providers; the agent found that one no longer exists and advised against another
- **Status:** Accepted. All six are built; four of them only from their documents, without a real answer

## Question

The first plan had OpenAI-compatible providers, Anthropic and Gemini. Which ones do we finish first?

## Options

| Provider | Decision | Reason |
|---|---|---|
| OpenAI, Gemini | **In** | Built |
| NVIDIA, Groq, OpenRouter, W&B Inference (CoreWeave) | **In** | They accept OpenAI's format, and the project we studied used the first three |
| Anthropic, Cerebras | Later | The owner has no use for them in the first release |
| GitHub Models | Out | [Closed on 2026-07-30](https://github.blog/changelog/2026-07-30-github-models-is-now-retired/) (checked 2026-12-29) |
| Ollama | Out | It runs on the user's own computer. A gateway on a server cannot reach it, and a gateway that calls private addresses can be misused |
| Embeddings | Later | A different kind of call with a different price |

## Decision and evidence

Users choose the model: an app can name any model of a provider it has a key for. There is no list of
allowed models. A paid key still needs a price for the model, or its cap could not hold.

"OpenAI-compatible" is a claim and not a proof. The documents of these four differ in which fields they
refuse or ignore, so each needs its own check with recorded real answers.

## What it costs us

Two formats instead of three. The experiment that translates Anthropic's streams stays, but proves
nothing about the product.

## What would change our mind

A user who needs one of the others.
