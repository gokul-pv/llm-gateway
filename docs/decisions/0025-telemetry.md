# 25. Numbers and traces that say nothing about a customer

- **Date:** 2026-12-31
- **Decided by:** Agent (Claude)
- **Status:** Accepted; built and tested

## Question

Whoever runs the gateway must see whether it works, how long its own steps take and why calls fail. How do we
show that without showing what customers ask, who they are, or a key?

## Options

| Question | Chosen | Not chosen |
|---|---|---|
| Following one call | **OpenTelemetry**, a common standard, with steps that we name by hand | Its automatic recording: it also writes down [addresses](https://opentelemetry.io/docs/specs/semconv/http/http-spans/) and [the texts of errors](https://opentelemetry.io/docs/specs/otel/trace/exceptions/), and those can hold a key |
| Counting | **`prometheus-client`**, on a port of its own | OpenTelemetry's way to Prometheus: its [package](https://pypi.org/project/opentelemetry-exporter-prometheus/) is still a beta, uses `prometheus-client` itself and builds the names by rules of its own |
| A trace that the caller names | **Ignored.** Each call begins a new one | Continuing it: strangers could then join their calls to others' traces and fill one without end. All our apps are strangers |
| Which calls get a trace | **All** | A share: a rare failure would often be missing. Needed only with many more calls |

## Decision

1. **Off unless it is set.** Then our code imports nothing for it, opens no port and starts no work.
2. **The code that writes numbers and traces never gets** a request, a key, a name or an error. It gets fixed words:
   the step, the cause and the provider's name from our own list. The model is left out, because its name is the caller's text.
3. **Causes:** `none`, `caller`, `cap`, `provider`, `gateway` (our mistake) and `database`. If our own code breaks in the
   middle of a stream, the app is told that the provider stopped, but the cause is `gateway`. A stored key
   that does not open counts as `gateway` too: a new version with the wrong decryption key must be noticed.
4. **The delay that the gateway adds** is the time until the answer, or the first piece of a stream, is ready, without the time in
   which we wait for a provider or for the caller's request. Only calls with an answer count. Refusals are quick and would hide slow calls.
5. **Calls come first.** Traces wait in memory, at most 2048 steps, and a thread sends them. What does not fit is dropped.
   If the port for the numbers is taken, the program says so in its log and goes on.
6. **Each program asks the database every 5 seconds**, so its loss also shows when no calls arrive.
7. **FastAPI's own traces are switched off.** It has some since a recent version, and an environment variable outside our settings
   could have sent them away.

## Evidence

- A test collector receives real traces, and a test reads the numbers. A planted text, provider key, gateway key, app name,
  model and the customer's ids are in neither, also when the provider repeats the key in an error.
- One call with a backup shows ten steps in one trace, and not in the trace that the caller named.
- With a pretend provider that waits 0.7 seconds, the added delay stays under 0.35. With a locked budget, the wait counts as ours.
- With a collector that never answers, 500 calls succeed, and the program still ends within a few seconds.
- 500 calls one after another took 64 ms in the middle with telemetry off and 62 to 64 ms with it on, most of it the pretend provider.
  This is no load test.

## What it costs us

- Ten more Python packages.
- Time in which a busy gateway only waits for its turn on the processor can look like the provider's.
- The port for numbers has no password. A network rule has to protect it.
- OpenTelemetry's library reads a few environment variables of its own, which start with `OTEL_`. Nobody should set them.

## What would change our mind

So many calls that sending all traces costs noticeable time. Then we keep only a share of the good ones.

*Outside facts checked on 2026-12-31.*
