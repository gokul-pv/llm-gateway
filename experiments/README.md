# Experiments

Small tests of the riskiest ideas, done before building the product. **None of this
is product code.** Everything runs on one computer with a pretend provider, needs no
real key and costs nothing.

Run all tests from the project folder (about a minute):

```bash
uv run pytest
```

Results are from 2026-12-28 on an Apple M2 with 8 GB of memory, Python 3.13.

## 1. Delay

**Question.** How much time does a Python gateway add, and is a provider's library
slower than direct calls?

```bash
uv run python -m experiments.delay.run
```

This takes about two minutes. Leave the computer alone while it runs.

**Method.** 100 calls per second are sent on a fixed schedule, directly and through each
version of the gateway. The provider reports how long it took for each call, and we
subtract that. The order is mixed, and everything runs three times.

**Result, streaming, in milliseconds added.** p50 is the middle value. 99 of 100 calls
are faster than p99.

| Version | p50 | p99 | p99 in single runs | CPU per call |
|---|---|---|---|---|
| **One shared `httpx2` client** (chosen) | 0.9 | 1.3 | 0.9 to 2.8 | 3.5 |
| Same, but decoding every event | 1.0 | 1.0 | 0.6 to 1.1 | 3.8 |
| `aiohttp` | 0.9 | 3.7 | 2.7 to 5.4 | 2.4 |
| OpenAI's library | 1.3 | 1.1 | 0.9 to 1.6 | 4.1 |
| New client for each call | 1.9 | 2.1 | 2.1 to 2.4 | 3.5 |

The time to the first piece looks alike: 0.4 to 3.6 ms added at p99. The full table is in
[`results.md`](delay/results.md), and every single timing is in `results.json`.

**What it means.** Python is fast enough at this load. A library costs a little CPU but
hardly any time, so speed is not a reason to avoid one.

**What it does not prove:**

- There is no database, encryption or real network here. Each adds time.
- A new connection to a real provider also needs an encrypted handshake, so "new client
  for each call" would look much worse in real life.
- Differences in p99 under about 2 ms are noise. For calls without streaming, some even
  come out negative. Each p99 rests on about 9 slow calls out of 900.
- Load generator, gateway and provider shared one computer.

*A mistake worth knowing:* our first version compared total times and showed that the
gateway made calls 25 ms *faster*, which is impossible. The pretend provider's own timing
varied more than the thing we measured. That is why it now reports its own time.

## 2. Spending cap

**Question.** Can calls push the provider's bill past the cap?

```bash
uv run pytest experiments/cap
```

To include glc, add the path to your copy: `GLC_PATH=/path/to/glc_v5`. The test works on
a temporary copy and gives it a temporary home folder.

**Method.** The same calls go to glc and to our design. The cap is worth ten calls. We
compare it with the *provider's* bill, not with what the gateway believes. The pretend
provider bills the whole answer even if the caller leaves, which is the worst case.

| Scenario | glc: bill compared with cap | Ours |
|---|---|---|
| 30 calls, one at a time | 100%, correct | 90% |
| 50 calls at once | **500%** | 90% |
| 30 streamed calls, one at a time | **300%** | 90% |
| 30 streamed calls, caller leaves early | **300%** | 80% |
| 120 mixed calls, 3 random orders | not run | 80% |
| Gateway killed in the middle | not run | 90% |

The percentages for our design come from the SQLite run. The same tests also **passed on
Postgres 18** on 2026-12-28 (all 9 tests; glc was not part of that run). They check
that the bill is between 50% and 100% of the cap. The exact percentages were not saved.
To run them: `REQUIRE_POSTGRES=1 uv run pytest experiments/cap`.

In the three bold rows glc refused nothing, so the percentage only depends on how many
calls we sent. Raw data: [`results.jsonl`](cap/results.jsonl).

**What it does not prove:**

- glc's own limits on calls per minute were raised for this test. See
  [what we learned from glc](../docs/architecture/lessons-from-glc.md).
- The upper limit for input tokens was an assumption here. [Section 5](#5-input-tokens) tests it.

### How long does a reservation take?

```bash
uv run python -m experiments.cap.speed
```

**Method.** Calls start on a fixed schedule. Each one reserves, waits as if a provider
answered, and settles. The table already holds 100,000 old calls. Three rounds in mixed order,
Postgres 18 on the same laptop, one gateway process with 10 connections.

| Reserving, in milliseconds | p50 | p99 | p99 in single rounds |
|---|---|---|---|
| 100 calls per second, 100 keys | 1.2 | 3.6 | 2.6 to 11.7 |
| 100 calls per second, one key | 1.2 | 5.3 | 5.2 to 6.0 |
| 200 calls per second, one key | 1.0 | 3.1 | 3.1 to 3.7 |
| 400 calls per second, one key | 0.9 | 10.8 | 5.9 to 25.7 |
| *Comparison:* only read | 0.7 | 1.4 | 1.2 to 4.2 |
| *Comparison:* do not wait for the disk | 1.0 | 3.6 | 3.1 to 7.2 |

Settling takes about as long, but with streaming the caller already has the answer by then. One key reached at
most about 5,200 calls per second. Raw data: [`speed.json`](cap/speed.json).

**What it means.** A typical call waits about 1 ms. The slowest 1% are around our limit of
5 ms and change a lot between rounds, so **this does not settle the question**. Neither
queueing for one key nor waiting for the disk explains them clearly.

**What it does not prove.** Laptop, database and test shared 8 GB of memory. In the
cloud, the database is on another machine, which adds a network trip. We repeat this on
the development server (task M0.7).

### And in the product?

```bash
POSTGRES_SERVER="postgresql:///postgres?host=/tmp" uv run python -m experiments.cap.queries
```

The product asks the database four times for each paid call. 100 calls per second by 50 customers, with
100,000 old calls and all known prices, on 2026-12-29 on the same laptop:

| Query, in milliseconds | p50 | p99 |
|---|---|---|
| Find the app | 0.6 | 1.7 to 2.1 |
| Find the key and the price | 0.7 | 1.5 to 1.7 |
| Reserve | 1.1 | 1.9 to 2.2 |
| Settle (the app already has its answer) | 0.9 | 1.4 to 1.6 |
| *Comparison:* an empty query | 0.4 | 0.7 to 0.8 |

**We leave them apart.** Combining two would save at most the time of an empty query, 0.4 ms, and the checks
between them would move into the database. With a database on another machine each query also needs a network
trip, so this has to be measured again there (task M0.7).

## 3. Compatibility

**Question.** Can OpenAI's own library read Anthropic and Gemini streams after we translate them?

```bash
uv run pytest experiments/compatibility
```

**Result: yes, for these examples.** The unmodified `openai` library (3.74.1) read text,
two tool calls and token counts from both. Private reasoning did not leak. A stream that
is cut off raises an error instead of looking finished. Every piece also matches
[OpenAI's published definition](https://github.com/openai/openai-openapi) at a fixed version.

**What it does not prove.** We wrote [the example streams](compatibility/fixtures/README.md)
by hand from the documentation. **No real provider was called.** Requests in the other
direction, images and errors before the stream starts are not covered.

## 4. Security demos

**Question.** Do our fixes stop attacks that hit a real gateway?

```bash
uv run pytest experiments/security
```

**Result.** Five incidents, each with a vulnerable version, a fixed version and one
shared check. The check fails on all five vulnerable versions and passes on all five
fixed ones. These are small models of each problem, not LiteLLM's code. The explanation is in
[lessons from incidents](../docs/security/lessons-from-incidents.md).

## 5. Input tokens

**Question.** We reserve for one token for each byte that we send. Is that ever too low?

```bash
uv run --with tokenizers --with jinja2 python -m experiments.tokens.measure FOLDER
```

**Method.** A model does not read our JSON. Its server turns messages and tools into one text, with
a program that is called a chat template, and that adds words of its own. We took the templates and
tokenizers of three open model families that our providers offer, and sent 1,000 random requests for
each through the gateway's own code. The texts include rare scripts, emoji, control characters, empty
messages, tools, calls of tools and schemas with references.

**Result, on 2026-12-29.** The limit was never too low.

| Model | Too low | Smallest distance | In that request: real tokens, our limit |
|---|---|---|---|
| Qwen3-32B | 0 of 1,000 | 89 tokens | 117, 206 |
| gpt-oss-20b | 0 of 1,000 | 54 tokens | 71, 125 |
| GLM-4.6 | 0 of 1,000 | 77 tokens | 129, 206 |

**What it means.** The JSON around each message is longer than what a template adds. The closest cases
are the shortest requests. None of the three writes references in a schema out.

**What it does not prove.** OpenAI and Google do not publish their templates, so for them only recorded
answers can show it. Hidden text for JSON schemas in answers is not in the test, because servers add it
outside the template. If a real count is higher than our limit, the call still costs its real price;
only the reservation was too small.
