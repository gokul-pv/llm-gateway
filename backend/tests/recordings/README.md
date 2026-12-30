# Recorded answers

Real answers from providers, for tests to replay. The text in them is invented. The
owner made them with the command below on 2026-12-29 and 2026-12-30. Gemini was overloaded once, and its real 503
is saved as `error_503`.

## Record a provider

`uv run python -m backend.tests.record <provider>` works for `gemini`, `nvidia`, `groq`, `openrouter` and
`wandb`. Each needs a free key. **Use a key without a payment method.** All of them are complete.

| Provider | Key | Model | What a free key may do (checked 2026-12-29) |
|---|---|---|---|
| NVIDIA | [build.nvidia.com](https://build.nvidia.com/settings/api-keys) | `nvidia/nemotron-3-ultra-550b-a55b` | We found no official number |
| Groq | [console.groq.com](https://console.groq.com/keys) | `openai/gpt-oss-20b` | [10 calls a minute, 100 a day](https://console.groq.com/docs/rate-limits) |
| OpenRouter | [openrouter.ai](https://openrouter.ai/settings/keys) | `nvidia/nemotron-3.5-super-vl:free` | [20 calls a minute, 50 a day](https://openrouter.ai/docs/api/reference/limits) |
| W&B Inference | [forge.coreweave.com](https://forge.coreweave.com/settings) | `openai/gpt-oss-20b` | [An allowance; then calls stop until you upgrade](https://docs.coreweave.com/products/inference/serverless/usage-limits) |

Every request is exactly what our gateway sends for that provider. A field that the gateway refuses for a
provider is not tried.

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
uv run python -m backend.tests.record gemini
```

It shows each call that is missing, asks for a "yes", and asks for the key without showing it. It sends
one call every 13 seconds. A new key can take a minute to work.

- **A model is overloaded:** it asks again after 15, 30 and 60 seconds.
- **A limit is reached, or the model stays overloaded:** it saves what it has and stops. Run it again later: it asks only for what
  is missing.
- **The provider refuses one request (status 400, 404 or 422):** it saves the refusal under the name of the call and
  goes on. It stops if the key is wrong, because then no call can work.
- **Record something again:** delete its two files first. The command never replaces a file.
- **The key comes back in an answer:** it stops, and nothing of that run is written.

It ignores proxy and certificate settings of the environment, so that only Google sees the key. On a
network that replaces certificates it fails; use another network.

The calls that begin with `sent_` are translated by the gateway itself, from the requests in
[openai_requests.py](../openai_requests.py). For each, the command prints how many input tokens the provider
counted and how many we reserve. **`OVER OUR LIMIT` means that the spending cap would not hold.**

## The files

| File | Content |
|---|---|
| `<provider>/<name>.body` | The bytes of the answer. Only the parts listed under `removed` were changed |
| `<provider>/<name>.json` | Date, request, status, a few headers, and what was removed |

`error_<status>` is an error that we did not plan, for example a reached limit.

Each project name, account, long number and answer id is replaced by `removed`, and a number without
quotes, such as the time of an answer, by `0`. On 2026-12-30 the command still wrote the bare word there, so
the six good answers of Groq and W&B Inference were not JSON. We put a `0` in its place, and removed one id. The names of the
headers that we left out are listed, without their values.

The owner sent Groq's three calls twice. The files of the second time end in `_second`, and were repaired in the same
way. Groq's own page listed all six calls, so [`test_logs.py`](../test_logs.py) compares our list with it.

Two values are encrypted by Google, so **we cannot read what is in them**:

- **`thoughtSignature` is in these files.** Google calls it an encrypted form of the model's thoughts.
  The next call of a tool conversation needs it, so the tests need it too.
- **`continuationToken` is removed.** Google sends it with an answer that was cut off. It holds the
  model's state, and whoever sends it with the same request can go on with that answer
  ([long decode](https://aistudio.google.com/docs/long-decode?generate-content=true), checked
  2026-12-29). The gateway never passes it on.

**Before you commit new recordings, read them.** The command knows only the patterns above.

## What the real answers showed

- Without its signature, a tool conversation gets status 400. With it, 200.
- With two tool calls at once, only the first has a signature. They come in separate events, and the
  end reason follows later, with an empty text.
- The end reason of a tool call is `STOP`, as for text.
- Thinking tokens are not part of `candidatesTokenCount`: 66 + 149 + 102 = 317 in total.
- The counts in a stream are running totals. The last ones are the right ones.
- Text can have a signature too, often in a last event with an empty text.
- An error of a streaming call says `text/event-stream`, but its body is plain JSON.
- The level `minimal` does not switch thinking off: `sent_plain` used 75 tokens for it, and 16 for its
  one sentence. So a small output limit can end an answer before its first word.
- The switch for cache writes, Google's word for a lost signature, and a tool result as plain text were
  each accepted.
- With a JSON schema, Google adds hidden text: 212 input tokens, where similar questions had about 50.
- A part of a schema that is used 25 times counts 25 times: 1,421 bytes cost about 4,680 tokens
  ([what we do about it](../../../docs/decisions/0015-gemini-translation.md)).
- One answer reports 2,647 tokens from a cache, although the request switched cache writes off.
- There were no headers about rate limits, and the 503 did not say when to try again.

Each of these was seen in one or a few answers. It does not prove that Gemini always does so.

**Groq and W&B Inference** (2026-12-30, 15 answers each, from the same model):

- Both accept everything that the gateway sends.
- Our limit for input tokens held in all 28 good answers. The closest: W&B Inference counted 70, and we reserved 157.
- **W&B Inference got stuck in a large JSON schema.** It began with the right fields, then wrote blanks up to our limit
  of 3,000 tokens. Blanks are allowed in JSON, so a schema does not forbid them. Groq finished the same request in 304
  tokens.
- An unknown model gets status 404 from both. W&B Inference leaves out the field `error` around it.
- Asked for two cities at once, both called the tool for the first one only.
- The stop word `five` changed nothing, because the model wrote `Five`.
- The thinking tokens are part of `completion_tokens`, unlike at Gemini.
- Both send the thoughts of the model in a field `reasoning`.
- Groq says how many calls and tokens are left. W&B Inference says nothing about it.
- W&B Inference reports tokens from a cache, Groq did not.

**NVIDIA** (2026-12-30, ten answers):

- It accepts tools, although the reference of this model does not name them.
- Our limit for input tokens held in all nine good answers. The closest: it counted 292, and we reserved 455.
- Its thoughts come in `reasoning_content`, and their tokens are part of `completion_tokens`.
- With a limit of 60 tokens, the model only thought. The answer was empty, and all 60 tokens count.
- We asked for two cities at once. The model called the tool for the first one only.
- An unknown model gets status 404 with plain text, not JSON.
- It said nothing about rate limits.
- It had switched the model off that we chose first: status 410, and an error in its own form without the
  field `error`.

**OpenRouter** (2026-12-30, 15 answers and one error, from NVIDIA as the seller):

- It accepts everything that the gateway sends, if the seller lists every field. This model does not list `stop` and
  `parallel_tool_calls`, and both calls got status 404: "No endpoints found that can handle the requested parameters".
- Our limit for input tokens held in all 12 answers with a text or a tool call. The closest: it counted 292, and we
  reserved 625.
- An unknown model gets status 400, not 404.
- A stream gives its end reason twice, the second time together with the token counts.
- Its thoughts come twice, in `reasoning` and in `reasoning_details`. It accepted the second one back after a tool.
- It finished the large JSON schema.
- It said nothing about rate limits.
- Earlier it answered 429 although our own limit was not reached: the seller behind the free model
  `z-ai/glm-5.3:free` was overloaded. It says so only in `metadata.raw`.
- One answer id was only partly removed at first, because the filter took out the number in its middle. It is
  repaired in the file and in the command.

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
