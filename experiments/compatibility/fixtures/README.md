# Example provider streams

We wrote these by hand from the providers' documentation. They are **not
recordings of real traffic**, so passing tests do not prove that the gateway
works with a live provider. That check is milestone M2 in
[milestones.md](../../../docs/product/milestones.md).

Each file has text, characters outside plain English, private reasoning that
must not leak, and two tool calls. The tests check that each event is valid
according to the provider's own Python library.

Formats checked on 2026-12-28:

- [Anthropic streaming](https://platform.claude.com/docs/en/build-with-claude/streaming)
- [Gemini streaming](https://aistudio.google.com/api-reference/generate-content/stream-generate-content)
