# 5. Apps always use OpenAI's format

- **Date:** 2026-12-28
- **Decided by:** Human (project owner); the agent interpreted the details
- **Status:** Accepted

## Question

Which formats can apps send, and which formats can providers speak?

## Options

| Option | Good | Bad |
|---|---|---|
| **Apps use OpenAI's format; providers may use any of three** | One format to learn and test | Some provider features have no place in it |
| Apps may use all three | Works with every vendor's library | Nine combinations to translate and test |

## Decision and evidence

The owner asked for OpenAI-compatible output and support for OpenAI-compatible, Anthropic and Gemini endpoints. The agent read "input" as the providers behind the gateway.

## What it costs us

Features such as visible reasoning are dropped. The guide must list what is lost.

## What would change our mind

The owner meant that apps should be able to *send* the other formats too.
