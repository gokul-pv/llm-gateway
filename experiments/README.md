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

### The same in the finished product

On the development server, with the product's own tables, rules for rows and ten connections (task M0.7):

```bash
POSTGRES_SERVER=... uv run python -m experiments.cap.reserve main >> FILE
uv run python -m experiments.cap.compare FILES
```

Five rounds straight to a Postgres on the same machine, and three from a pod inside the test cluster, on 2027-01-01. The limit of
[decision 4](../docs/decisions/0004-postgres-before-redis.md) is 5 ms at p99. Middle round, lowest and highest in brackets:

| Reserving, in milliseconds | p50 | p95 | p99 | p99 in the cluster |
|---|---|---|---|---|
| 100 calls/s, 100 apps | 2.2 (2.0 to 2.3) | 3.3 (3.1 to 3.4) | 4.0 (3.4 to 4.2) | 4.5 (3.5 to 6.4) |
| 100 calls/s, one app | 2.1 (2.0 to 2.1) | 3.2 (2.9 to 3.5) | 4.1 (3.5 to 7.6) | 4.4 (3.5 to 10.9) |
| 200 calls/s, one app | 1.9 (1.9 to 2.1) | 3.1 (3.0 to 3.4) | 3.9 (3.7 to 5.9) | 4.6 (3.7 to 6.2) |
| 400 calls/s, 100 apps | 1.9 (1.9 to 1.9) | 3.1 (3.0 to 3.3) | 4.2 (4.1 to 4.4) | 4.2 (3.9 to 11.9) |
| 400 calls/s, **one app** | 4.8 (4.3 to 8.1) | 19 (16 to 81) | **34 (27 to 124)** | **224 (43 to 351)** |

**The limit holds in the middle round up to 400 calls per second, if they belong to many apps, and up to 200 for one app.** Single rounds
went over it. One key can do about 410 calls per second (401 to 416). Calls of one key wait for each other, and each waits twice for this disk, which needs about 1 ms.
On the laptop it was 5,200; we did not look for the reason.

**What does the repair of account deletions cost?** That [repair](../docs/decisions/0021-accounts.md) adds a lock to each reservation. Both versions took turns,
with the same number of rounds. **Nothing that we can measure:**

| p99 of reserving, in milliseconds | Without | With the repair |
|---|---|---|
| 100 calls/s, 100 apps | 4.0 (3.4 to 4.2) | 3.8 (3.7 to 4.1) |
| 100 calls/s, one app | 4.1 (3.5 to 7.6) | 4.0 (3.7 to 4.2) |
| 200 calls/s, one app | 3.9 (3.7 to 5.9) | 4.0 (3.8 to 4.7) |
| 400 calls/s, 100 apps | 4.2 (4.1 to 4.4) | 3.9 (3.7 to 10.3) |
| 400 calls/s, one app | 34 (27 to 124) | 31 (26 to 100) |
| Most calls per second on one key | 410 (401 to 416) | 405 (401 to 415) |

In the cluster, with three rounds each, the middle p99 with the repair was between 0.2 ms lower and 1.3 ms higher (up to 400 calls per second over many
apps). The rounds of one version differ more than that among themselves. Raw data: `cap/reserve-*.jsonl`.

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

## 6. The whole gateway in a cluster

**Question.** How much delay does the finished gateway add, where does it break, and does the spending cap hold
while things break?

```bash
make cluster
uv run python -m experiments.cluster.lab 4 5     # the number of copies, and our own pretend provider
uv run python -m experiments.cluster.load delay  # also: steps, one-key, streams
uv run python -m experiments.cluster.failures kill      # also: stop, restart, freeze, provider, later
uv run python -m experiments.cluster.updates good       # also: bad, by-hand
uv run python -m experiments.cluster.scaling
./experiments/cluster/signed.sh origin/main
uv run python -m experiments.cluster.leaked_key gateway-key   # decryption-key: last, it makes stored keys useless
```

**On AWS: prepared, not run.** The same programs, started by [`cluster/aws/load.sh`](cluster/aws/load.sh) ([plan of the day](../docs/guides/aws-day.md#load)). What
depended on the test cluster, and what stands for it there:

| In the test cluster | On AWS |
|---|---|
| Everything on one machine | Load maker and pretend provider on a machine of their own, closed to all others |
| The product's gateway, with an unsigned image | A second gateway beside the product: the signed image, its own database and key pair, and one file that is laid in |
| Ports of the machine; `psql` in the database's pod | Names inside the cluster; `psql` in the load maker's pod |
| Processor time of each part, read on the machine | Only the gateway's copies and the load machine. The database's is on Amazon's pages |
| `restart` and `freeze` of Postgres | `failover`: the standby takes over |
| One machine, so none can be lost | `machine`: one with a gateway goes away without a warning |
| `updates`, `leaked_key` | Not there. The updates are a film of the day, with the product itself |

**Method.** On 2027-01-01 on the development server: 4 processors (2 cores of a Xeon 8488C), 15.3 GiB, and **everything on this
one machine**: cluster, database, pretend provider, monitoring and load maker. About 0.75 of the 4 processors was always
used outside our view, by the platform that the server itself runs on. A real cluster has other numbers.
Calls start on a fixed schedule. The provider says how long it took itself, and that is subtracted. A stream has 20 pieces in
0.15 seconds, if nothing else is said. Measurements ran three times, and the tables show the middle value, with the lowest and highest in brackets.
**Only once:** the open streams, and the failures of a provider.

**After every test** we compared three sums for each key: the cap, our own books (charged and still reserved), and the
provider's own bill. In each test one more customer, with a cap for about eight calls, asked for far more. **No cap was
passed in any test**, by our books or by the bill, and the bill was never higher than our books. Raw data:
[`cluster/results/`](cluster/results).

### Delay (limit: 10 ms at p99)

**Not reached on this machine.** The middle call is well below it, the slowest 1% are not.

| Load | Copies | Added p50, ms | Added p99, ms |
|---|---|---|---|
| 20 streams/s | 1 | 6.0 (5.4 to 6.1) | 15.4 (11.9 to 19.5) |
| 50 streams/s | 1 | 5.3 (5.1 to 5.3) | 16.6 (16.4 to 19.1) |
| 100 streams/s | 1 | 6.3 (6.1 to 7.4) | 38.5 (22.7 to 101.5) |
| 50 whole answers/s | 1 | 6.7 (6.5 to 6.7) | 15.5 (12.4 to 19.3) |
| 20 streams/s | 4 | 5.9 (5.6 to 6.3) | 15.7 (7.8 to 16.1) |
| 50 streams/s | 4 | 5.0 (4.8 to 5.2) | 17.5 (15.8 to 18.9) |
| 100 streams/s | 4 | 6.4 (5.7 to 7.0) | 53.0 (34.5 to 58.4) |
| 50 whole answers/s | 4 | 7.2 (6.7 to 7.2) | 11.6 (11.3 to 15.4) |

p99 rests on 2 to 8 slow calls in each round, so it moves a lot. We do not know how much of it is the busy machine and how much is ours.

### Breaking point

| | Calls per second |
|---|---|
| One copy, streams, calm (p50 under 10 ms) | 100 |
| **One copy, the most it can do** | **about 150**: p50 30 ms, p99 236 ms. At 200, callers wait more than a second and the first get 503 |
| One customer's key on one copy | The same, 150. At 200 the limit of 100 open calls for each customer answers 429 |
| One key in the database alone ([section 2](#the-same-in-the-finished-product)) | about 410 |
| Four copies | about 200: p50 88 ms. At 250 the whole machine is full |

- **The gateway's own processor breaks first.** One copy is one Python process and uses one processor. At 150 streams per second that one is 90% busy; the
  database uses 0.24, the load maker 0.22. With four copies, the machine's four processors are full before the gateway is.
- **Open streams** (one run): 1,000 at once on one copy, all complete, with 116 MiB of memory. Of 1,500, all were complete too, but those above
  1,000 **waited in silence for about 31 seconds**: a copy opens at most 1,000 connections to providers, and the time limit for getting a free one is 300
  seconds, not the 10 that we have for connecting. **Repaired after this test:** a call now waits at most 10 seconds, then gets 503 and costs nothing. The load test
  was not repeated.

### Automatic scaling

Allowed: 2 to 6 copies. 100 calls per second for two minutes, and streams of four minutes all the time. Three rounds: all six copies were ready after 26 to 51
seconds. They went away about five minutes after the load (Kubernetes waits that long), and each that stopped first finished its streams, up to 97
seconds. **None of 441 streams and 36,021 short calls broke.** While the new copies started, calls were slow: p99 299 to 876 ms.

### Failures

40 streams of 45 seconds were running, and 20 short calls arrived each second on four copies. Three rounds of each of the first four rows, one of the others.

| What we did | What callers saw | What was charged |
|---|---|---|
| Killed one copy by force | Its own streams broke: 9, 9 and 14 of 40. No other call | Their reservations stayed, and were charged in full after 15 minutes |
| Stopped one copy in the normal way | Nothing. All streams came to their end | The real cost |
| Stopped Postgres; it started again by itself | No stream broke. New calls got 503 for 0.3, 12 and 20 seconds: Kubernetes waits longer before each new start | 3 calls each time could not be settled. Charged in full after 15 minutes |
| Froze Postgres for 20 seconds | No stream broke. New calls got 503, each after 5 seconds; those of the last 5 seconds got their answer | The real cost |
| Provider silent after three pieces | A line every 15 seconds, then an error event after 300 seconds | The full reservation |
| Provider slow: 20 seconds until the first piece | The whole answer. The stream begins after 15 seconds without a piece | The real cost |
| Provider breaks in the middle | An error event, no `[DONE]`. Also with a backup, because a part had already arrived | The full reservation |
| Provider never answers | 504 after 300 seconds; a stream gets an error event | The full reservation |
| Provider answers 503 | With a backup: the backup's answer, 14 of 14. Without: 503 | The full reservation for the first try, the real cost for the backup |

### Updates

20 short calls each second on a new connection each, and every three seconds a new stream of four minutes, on four copies. Three rounds each.

| What we did | Streams broken | Short calls refused by mistake | How long |
|---|---|---|---|
| A good version | **0 of 249** | **0 of 14,859** | 3 min 43 s until all copies were new |
| A version with a wrong decryption key | **0** running ones. 10 of 85 new ones were refused | 668 of about 5,070, all on the one new copy | It went away by itself 55 to 56 s after the command, about 40 s after its copy was ready |
| A person goes back when half of the copies are new | **0 of 147** | **0 of 8,696** | 1 to 2 s until the update stopped |

### Which version may start, and leaked keys

- **Our own signature:** the image that GitHub built and signed for `05f985e` started under the chart's rule, control API, gateway and database change,
  14 seconds from nothing. In the same namespace three others were refused: our own image without a signature, a base image, and one that another project signed
  ([output](cluster/results/signed.txt)). This test also found that the chart could not be installed without monitoring; repaired.
- **A leaked gateway key**, three rounds: found in the list and cancelled in 0.01 seconds by a program. No call that began later was accepted: 99 of 99 got 401.
  A stream that was running went to its end.
- **A leaked decryption key**, three rounds: 13 seconds until every copy had a new pair and one customer had entered a new provider key. Until then that customer's calls got
  424. Gateway keys and spending stayed.
- These are the times of programs. A person needs minutes to notice, to find the right app and to decide.
- **Missing in the documents:** there were no steps for any leaked key, except one sentence for provider keys. They are now in
  [a guide](../docs/guides/leaked-keys.md). Two traps are in it: a new decryption key that goes out as a *new version* is taken for a fault, and
  the check brings the leaked key back. And on AWS there is no command for a new pair.

**What all of this does not prove:**

- Several machines, a real network between the parts, a load balancer, or a real provider.
- Hours of load. The longest test took nine minutes.
- Whether 10 ms at p99 holds on a machine where the gateway does not share its processors with everything else.
- More than one failure at a time, a full disk, and a database that comes back without its last writes.
