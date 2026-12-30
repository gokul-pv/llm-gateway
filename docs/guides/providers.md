# Providers, models and fields

Your app always uses OpenAI's format. This page says what each provider makes of it.

## Choose a model

Write the provider, a slash, and the provider's own name for the model. There is no list of allowed
models: any model works that your key can use.

| Provider | Example | Models | Proven with the real provider? |
|---|---|---|---|
| OpenAI | `openai/gpt-...` | [list](https://developers.openai.com/api/docs/models) | No |
| Gemini | `gemini/gemini-helium` | [list](https://aistudio.google.com/docs/models) | Recorded answers |
| NVIDIA | `nvidia/nvidia/nemotron-3-ultra-550b-a55b` | [list](https://build.nvidia.com/models) | Ten recorded answers |
| Groq | `groq/openai/gpt-oss-20b` | [list](https://console.groq.com/docs/models) | 15 recorded answers |
| OpenRouter | `openrouter/openai/gpt-...` | [list](https://openrouter.ai/models) | 15 recorded answers |
| W&B Inference (CoreWeave) | `wandb/openai/gpt-oss-120b` | [list](https://docs.coreweave.com/products/inference/serverless/models) | 15 recorded answers |

**Providers switch old models off.** NVIDIA did that with `openai/gpt-oss-120b` on 3 September 2026, and answers
[410](../../backend/tests/recordings/nvidia/error_410.body) since then. Your app gets that status too.

**NVIDIA publishes no prices.** It bills nothing for tokens and limits the number of calls ([its FAQ](https://build.nvidia.com/faq),
checked 2026-12-30). The page lists its 17 models for chat without a price. NVIDIA changes its list often:
[the current one](https://integrate.api.nvidia.com/v1/models) also has models that are not for chat.

**With a key marked free,** every model works at once. **With a paid key,** the gateway needs a price for
the model, or the spending cap could not hold.

**Some models need a free key, whatever their price,** because they also bill for searches or run other
models: OpenAI's search and research models, Groq's `compound`, and at OpenRouter `:online`, presets
(`@preset/...`), its own routers (`openrouter/...`) and models that search by themselves (`perplexity/...`).

## Fields

- **sent:** the provider gets it.
- **left out:** it is only a label or a hint, so the answer stays the same.
- **refused:** you get an error with status 400 that names the field, before anything is paid.
  A value that changes nothing, such as `"frequency_penalty": 0`, is never refused.

| Field | openai | gemini | nvidia | groq | openrouter | wandb |
|---|---|---|---|---|---|---|
| `frequency_penalty` | sent | sent | sent | refused | sent | sent |
| `logit_bias` | sent | refused | refused | refused | sent | sent |
| `logprobs` | sent | refused | refused | refused | sent | sent |
| `metadata` | sent | left out | left out | left out | left out | left out |
| `parallel_tool_calls` | sent | refused | refused | sent | sent | sent |
| `presence_penalty` | sent | sent | sent | refused | sent | sent |
| `prompt_cache_key` | sent | left out | left out | left out | sent | left out |
| `reasoning_effort` | sent | sent | sent | sent | sent | sent |
| `response_format` | sent | sent | refused | sent | sent | sent |
| `safety_identifier` | sent | left out | left out | left out | left out | left out |
| `seed` | sent | sent | refused | sent | sent | sent |
| `stop` | sent | sent | sent | sent | sent | sent |
| `store` | sent | sent | left out | left out | left out | left out |
| `temperature` | sent | sent | sent | sent | sent | sent |
| `tool_choice` | sent | sent | sent | sent | sent | sent |
| `tools` | sent | sent | sent | sent | sent | sent |
| `top_logprobs` | sent | refused | refused | refused | sent | sent |
| `top_p` | sent | sent | sent | sent | sent | sent |
| `user` | sent | left out | left out | sent | sent | left out |
| `verbosity` | sent | refused | refused | refused | sent | refused |

A provider can support a field for some of its models only. Then its own error tells you.

**Set `max_tokens` when you ask for JSON.** With a large schema, `gpt-oss-20b` at W&B Inference began correctly, then
wrote only blanks up to the output limit. A paid key pays for them. The end reason is `length`
([recorded](../../backend/tests/recordings/wandb/sent_large_schema.body) on 30 December 2026). Groq finished the same request.

Fields for images, audio, web search and other extras are refused for every provider: they cost more than
the tokens we can count. `n` can only be 1, and `service_tier` only `default`.

## Messages

| | openai, openrouter | gemini | nvidia, groq, wandb |
|---|---|---|---|
| `developer` role | sent | becomes an instruction | becomes `system` |
| `name` of a speaker | sent | refused | refused |
| Text in several parts | sent | sent | joined to one text |
| `strict` of a tool | sent | left out | groq: sent, others: left out |

**Thoughts of a model:** some providers add fields such as `reasoning` to an answer. Your app gets them, and
may send them back. Only OpenRouter gets `reasoning_details` again, because some of its models need it to
go on after a tool.

## Which models can my app use?

`GET /v1/models` answers in OpenAI's format, so a menu of models in your app works. It lists the models
that we know, for the providers you have a key for. You can also use models that are not on the list:

- **With a key marked free:** any model, at once.
- **With a paid key:** enter the model's price first ([how](setup.md#models-and-prices)). **The cap is then only as
  right as that price.** Models that also cost something for a search or for each call stay refused, because
  a price for tokens cannot limit that.

## Another provider as a backup

You can choose a backup for a model, for example `groq/...` for `openai/...`
([how](setup.md#choose-a-backup)). If the first provider cannot be reached, is overloaded or fails before
its first piece of the answer, the same call goes to the backup. **The backup's company then gets the whole text.**
Without your choice, no second company ever gets it.

- The header `X-Gateway-Model` of each answer says which model wrote it.
- The backup needs a stored key and, if the key is paid, a price and room under its own cap.
- A field that the backup's provider does not support makes the switch fail. The table above shows them.
- Both tries can cost money.

## What a refused call costs

Nothing, if we could not reach the provider or if the provider does not know your key. Gemini and OpenRouter
say in their documents that they do not bill an answer with an error. The others do not say it, so we charge
the most that the call could have cost ([sources](../decisions/0019-prices-months-and-refusals.md)).

## Rate limits

With each call we keep what the provider says about its own limits. The page **Rate limits** shows the last
numbers of each model, or that the provider said nothing within a day. Groq sends them, and OpenAI
says that it does. Gemini, NVIDIA, OpenRouter and W&B Inference did not in our recordings, so below the numbers the page also
says what each provider publishes:
[NVIDIA](https://build.nvidia.com/faq), [OpenRouter](https://openrouter.ai/docs/api-reference/limits) and
[W&B Inference](https://docs.coreweave.com/products/inference/serverless/usage-limits), checked 2026-12-30. Those are general
numbers and not those of your account, so no bar is drawn from them.

**For a provider that sends none, enter your limits on that page.** For Gemini they are in
[AI Studio](https://aistudio.google.com/rate-limit), for each project and model. The page then compares them with
our own count, which does not know calls outside the gateway:

- **A day** begins at midnight in California for Gemini ([its rule](https://aistudio.google.com/docs/rate-limits),
  checked 2026-12-30). For the others we count the last 24 hours.
- **A minute** is the busiest one of the last 24 hours. For Gemini, only the input counts for its tokens.

These numbers only show how close you are. No call is stopped because of them. If the provider sends its
limits, those count.

| Provider | Requests | Tokens |
|---|---|---|
| Groq | for a day | for a minute |
| OpenAI | not documented for these headers | not documented for these headers |

**We only name a time window that the provider documents** ([Groq](https://console.groq.com/docs/rate-limits#rate-limit-headers),
[OpenAI](https://developers.openai.com/api/docs/guides/rate-limits#rate-limits-in-headers), both checked 2026-12-30).

## Silent streams

If a provider is silent in the middle of a stream for 15 seconds, your app gets a line that begins with a
colon. OpenAI's library ignores it. It keeps proxies from closing the connection. **Before the provider's
first answer we cannot send it,** because we don't know yet whether the call succeeds.

## OpenRouter

OpenRouter passes a call on to one of many sellers with different prices. For a paid key we send the
price that we reserved for as the highest allowed one. If no seller is that cheap, OpenRouter refuses
the call. We also ask only for sellers that support every field of the call, because the others would
ignore a field silently, even the output limit. If no seller supports them all, you get status 404 and our message
says so. Many free models do not support `stop` or `parallel_tool_calls`.

We switch off the web search that you may have enabled for your whole OpenRouter account. **Other plugins
of your account can still cost extra.** If OpenRouter then reports a higher cost than the tokens, we charge
that cost, but the reservation did not include it.

## Sources

Checked on 2026-12-29: [Groq, unsupported features](https://console.groq.com/docs/openai),
[Groq, API reference](https://console.groq.com/docs/api-reference#chat-create),
[NVIDIA, one model's definition](https://docs.api.nvidia.com/nim/reference/meta-llama-3_1-8b-infer) and
[NVIDIA's own client](https://github.com/langchain-ai/langchain-nvidia/blob/main/libs/ai-endpoints/langchain_nvidia_ai_endpoints/chat_models.py)
(it asks for the token count in a stream, which the definition does not mention),
[OpenRouter, choosing a seller](https://openrouter.ai/docs/guides/routing/provider-selection),
[OpenRouter, endings of names](https://openrouter.ai/docs/guides/routing/model-variants/overview),
[OpenRouter, plugins](https://openrouter.ai/docs/guides/features/plugins),
[W&B Inference, chat completions](https://docs.coreweave.com/products/inference/serverless/api-reference/chat-completions).
Gemini has [its own record](../decisions/0015-gemini-translation.md).
