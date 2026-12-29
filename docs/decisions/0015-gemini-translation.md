# 15. Gemini's thought signature travels with the tool call, and we store nothing

- **Date:** 2026-12-29
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted. Built, and tested with recorded answers of the real Gemini

## Question

Gemini adds a `thoughtSignature` to a tool call: its own thoughts, encrypted. It wants it back with the
tool's result. Without it, the real Gemini
[answered 400](../../backend/tests/recordings/gemini/tool_result_without_signature.body). OpenAI's
format has no place for it. Where does it live in between, and what if an app loses it?

## Options

| Where | Good | Bad |
|---|---|---|
| **In the tool call, as `extra_content.google.thought_signature`** | Nothing is stored. Google's own OpenAI-compatible address does the same. OpenAI's Python library keeps it | Not in OpenAI's format. An app that builds the message itself loses it |
| Hidden in the id of the tool call | Almost every app sends the id back | An id of hundreds of letters. A conversation could not move to another provider, whose ids may have a limit |
| In our database | The app sees nothing | We would store a part of the conversation, which we promise not to do, and need one more write for each call |
| Use Google's OpenAI-compatible address, without a translation | Little code | [Beta](https://aistudio.google.com/docs/openai). Google decides what is dropped without a word |

| If the app lost it | Good | Bad |
|---|---|---|
| **Send Google's own word for "no signature"** | The app works, also with a conversation that another provider began | The model starts its thinking again, so an answer can be worse. Nobody is told |
| A clear error | Honest | Apps that work with OpenAI would fail here, although they did nothing wrong |

## Decision and evidence

**The signature stays in the tool call.** OpenAI's Python library 3.74.1 kept it in a whole answer and in
one put together from a stream, and sent it back when the app only appended the message. Our test compares
the result with the request that the real Gemini accepted. OpenAI itself never receives the field.

**A lost one is replaced** by `skip_thought_signature_validator`, which
[Google documents](https://aistudio.google.com/docs/thought-signatures?generate-content=true#faqs) for
conversations from another model, but advises against in general. Only the first call of a step gets it.
Models with a name that starts with `gemini-2` do not need one and do not get one. The real Gemini
[accepted it](../../backend/tests/recordings/gemini/sent_tool_without_signature.body) once.

**Signatures on normal text are dropped.** Google recommends returning them, but does not require it.

**What Gemini cannot do is refused**, before anything is reserved, if leaving it out would change the
answer:

| Field | What happens |
|---|---|
| `logit_bias`, `logprobs`, `top_logprobs`, `verbosity`, `parallel_tool_calls: false`, the `name` of a speaker, a `seed` over 32 bits | Refused with 400, and the field is named |
| `reasoning_effort` | `minimal` to `xhigh` are passed on. `none` and `max` are refused: thinking cannot be switched off in Gemini 3 and 4 |
| `temperature`, `top_p` | Passed on, but [ignored by Google](https://aistudio.google.com/api-reference/generate-content/generate-content?api-version=v1) since Gemini 3.6 |
| `strict` of a tool or a schema, name and description of a schema | Dropped. Gemini gets the schema itself |
| `metadata`, `user`, `safety_identifier`, `prompt_cache_key` | Dropped. They do not change the answer |
| System messages in the middle of a conversation | Moved to the front, the only place Gemini has |

**An end that went wrong is an error.** Google has reasons such as `MALFORMED_FUNCTION_CALL`. A reason that
we do not know is treated the same way, and never as a complete answer.

**For the cap:**

- Thinking tokens are charged as output. Google's output limit includes them.
- We switch off *cache writes*, copies that Google keeps of the beginning of a request. From
  [12 January 2027](https://aistudio.google.com/docs/caching?generate-content=true) they cost 1.25 times
  the input price, and we reserve only the simple price. Reading from the cache stays possible.
  The real Gemini [accepted the switch](../../backend/tests/recordings/gemini/sent_plain.body).
- For input we reserve one token for each byte we send. All nine recorded answers stay far below that.
  But Google adds hidden text for a JSON schema: about 1.4 tokens for each byte of the recorded one. So
  the bytes of a schema count three times. **Large schemas, `json_object` and many tools are not
  measured.** The tool we recorded cost about a quarter of a token for each byte, so tools get no margin.
- A kind of token that we do not know counts as output, the more expensive kind.

*Outside facts checked on 2026-12-29.*

## Open: a schema that uses one part many times

A JSON schema can define a part once (`$defs`) and refer to it many times (`$ref`). We do not know if
Google counts such a part once or each time. The recording command measures it with
`sent_repeated_schema`: 1,425 bytes, but about 12,000 with each reference written out.

| Google counted | Meaning | Then |
|---|---|---|
| Up to about 2,000 tokens | The part counts once | Three for each byte stays |
| More than about 3,000 tokens | The part probably counts each time, **even if the command prints `OK`** | We reserve for the size with each reference written out, also in tools |

We would not refuse large schemas instead: the cap already refuses what is too expensive. The size can be
added up for each part, without writing the schema out, because a few parts that use each other twice
could fill the memory.

**A schema that refers to itself** has no such size. Then we would refuse it with 400. Today the gateway
passes it on, reserves three for each byte, and Google decides. Nothing of this is built.

## What it costs us

- A signature is input, and is paid for each time it is sent back.
- We charge cached input at the full price, so we count more than Google bills.
- An app can change a signature. That harms only its own conversation.

## What would change our mind

Answers after a replaced signature are clearly worse: then we refuse. OpenAI's format gets a place for
such data. Google switches `generateContent` off, which it already calls *legacy*.
