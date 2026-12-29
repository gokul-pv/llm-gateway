# Recorded answers

Real answers from providers, for tests to replay. The text in them is invented. **There are no
recordings yet:** the owner makes them with the command below.

## Record Gemini

You need a free key. Make it in [Google AI Studio](https://aistudio.google.com/apikey)
([Google's steps](https://aistudio.google.com/docs/api-key)):

1. Sign in. A new user accepts the terms and gets a project and a key at once.
2. Otherwise open **API keys** and choose **Create API key**.
3. Do **not** choose **Set up billing**. Without billing the project stays on the free tier.
4. If the project shows **Verification needed**, verify it with a phone
   ([Google's steps](https://aistudio.google.com/docs/verification)).

Then run this in a normal terminal, from the top folder of the repository:

```bash
uv run python -m backend.tests.record_gemini
```

It shows each call, asks for a "yes", and asks for the key without showing it. It sends 11 small
calls, one every 13 seconds. A new key can take a minute to work.

- **A limit is reached:** it saves what it has and stops. Run it again later: it asks only for what
  is missing.
- **Record something again:** delete its two files first. The command never replaces a file.
- **The key comes back in an answer:** it stops, and nothing of that run is written.

It ignores proxy and certificate settings of the environment, so that only Google sees the key. On a
network that replaces certificates it fails; use another network.

## The files

| File | Content |
|---|---|
| `gemini/<name>.body` | The bytes of the answer. Only the parts listed under `removed` were changed |
| `gemini/<name>.json` | Date, request, status, a few headers, and what was removed |

`error_<status>` is an error that we did not plan, for example a reached limit.

Each project name, account, long number and answer id is replaced by `removed`. The names of the
headers that we left out are listed, without their values. A `thoughtSignature` stays, because the
next call needs it. Google calls it an encrypted form of the model's thoughts and does not say what
else is in it.

**Before you commit new recordings, read them.** The command knows only the patterns above.

## What we took from Google's pages

Checked on 2026-12-29:

| Fact | Source |
|---|---|
| Address, and the key in the header `x-goog-api-key` | [API reference](https://aistudio.google.com/api-reference) |
| Request, answer and token counts | [generateContent, v1](https://aistudio.google.com/api-reference/generate-content/generate-content?api-version=v1) |
| Streaming with `alt=sse` | [streamGenerateContent, v1](https://aistudio.google.com/api-reference/generate-content/stream-generate-content?api-version=v1) |
| `v1` is the stable version | [API versions](https://aistudio.google.com/api-reference/api-versions) |
| `gemini-helium` is stable and free of charge on the free tier | [model page](https://aistudio.google.com/docs/models/gemini-helium) |
| Thinking cannot be switched off; `minimal` is the lowest level | [thinking](https://aistudio.google.com/docs/thinking?generate-content=true) |
| A tool call must come back with its signature, otherwise status 400 | [thought signatures](https://aistudio.google.com/docs/thought-signatures?generate-content=true) |
| Form of an error | [API errors](https://aistudio.google.com/docs/api-errors?generate-content=true) |
| The free limits of this model are shown only after login; each project has its own | [rate limits](https://aistudio.google.com/docs/rate-limits) |
| Google may use free content, and people may read it. Different rules hold in the EEA, Switzerland and the UK | [terms](https://aistudio.google.com/docs/terms#unpaid-services) |

Google calls `generateContent` *legacy* but "fully supported", and recommends its newer
[Interactions API](https://aistudio.google.com/docs/interactions-overview) for new projects. We
record `generateContent`, because our translation experiment uses it. Changing that is a decision
for the owner.
