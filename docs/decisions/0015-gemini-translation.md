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
  **We have no proof that it stops the copies:** one later answer reports 2,647 tokens read from a cache.
- For input we reserve one token for each byte we send, with the references of a schema written out, and
  500 more if the answer must be JSON. See the next part.
- A kind of token that we do not know counts as output, the more expensive kind.

*Outside facts checked on 2026-12-29.*

## Our first rule for schemas was wrong

A JSON schema can define a part once (`$defs`) and refer to it many times (`$ref`). Our first rule counted
each byte of a schema three times, because the first small schema had cost 1.4 tokens for each byte. Then
we measured a schema that uses one part 25 times. We had reserved 4,583 tokens, and the real Gemini
[counted 4,728](../../backend/tests/recordings/gemini/sent_repeated_schema.body): **a call could have
gone over the cap.** Google counts the part each time.

| Recorded schema | Bytes | Written out | Tokens, without the question | We now reserve for the whole call |
|---|---|---|---|---|
| Small | 119 | 119 | about 166 | 901 |
| Large | 3,772 | 5,411 | about 1,970 | 11,589 |
| One part, 25 times | 1,421 | 11,570 | about 4,680 | 13,541 |

This looks like a fixed part of roughly 120 tokens and 0.4 for each written-out byte. We reserve 500 and
1.0. Three times the written-out size would be safe too, but would refuse good calls near the cap. All 15
real counts are now below half of our limit. **Three schemas are a small sample**; task 3.5 measures more.

- **We only add sizes up.** Parts that use each other twice stand for billions of bytes after a few
  hundred, so we never write a schema out. More than 10 MB, or more than 100 steps from part to part, is
  refused with 400.
- **A schema that refers to itself is refused**, because it has no size. So is each reference that is not
  `#/$defs/<name>` or `#/definitions/<name>`, and each of `$id`, `$anchor`, `$dynamicAnchor`,
  `$dynamicRef` and `$recursiveRef`. This also holds for these words inside an example or a fixed value.
- **Tools count in the same way**, because they can have references too. No recording measures that. Twenty
  tools without references cost about a quarter of a token for each byte.

## What it costs us

- A signature is input, and is paid for each time it is sent back.
- We charge cached input at the full price, so we count more than Google bills.
- An app can change a signature. That harms only its own conversation.

## What would change our mind

Answers after a replaced signature are clearly worse: then we refuse. OpenAI's format gets a place for
such data. Google switches `generateContent` off, which it already calls *legacy*.
