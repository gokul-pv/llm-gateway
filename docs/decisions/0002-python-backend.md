# 2. Python with FastAPI and Starlette

- **Date:** 2026-12-28
- **Decided by:** Human (project owner) chose Python; the agent chose the libraries
- **Status:** Accepted

## Question

Is Python fast enough for a service that sits in front of every call?

## Options

| Option | Good | Bad |
|---|---|---|
| **Python: FastAPI, with plain Starlette for the forwarding route** | One language; strong AI ecosystem | More CPU for each call |
| Go or Rust | Much less CPU | Second language; slower to build |

## Decision and evidence

Python. In [our test](../../experiments/README.md#1-delay) forwarding added about 1 ms at the median at 100 calls per second, and 1 to 3 ms at p99. A model usually takes far longer than that to answer.

FastAPI is built on Starlette, so both work together. The forwarding route does not need FastAPI's extra features.

## What it costs us

About 3.5 ms of CPU for a stream of 20 pieces, so more machines at large scale than Go would need. We did not measure Go.

## What would change our mind

The full gateway, with database and encryption, adds more than 10 ms at p99 in M5.
