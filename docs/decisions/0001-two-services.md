# 1. Split login and forwarding into two services

- **Date:** 2026-12-28
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted

## Question

Should one program handle the web page and the calls from apps?

## Options

| Option | Good | Bad |
|---|---|---|
| One service | Simplest to run | A break-in through the web part can read every provider key |
| **Two services, one codebase** | The web part cannot decrypt keys; each scales alone | Two things to deploy |
| Many small services | Very flexible | Far too much work for this size |

## Decision and evidence

Two services. This is based on reasoning, not on an experiment. In the [incidents we studied](../security/lessons-from-incidents.md), stored provider keys were the prize, so the part that is easiest to attack should not be able to read them.

## What it costs us

Two deployments and two sets of access rights.

## What would change our mind

If the access rights turn out to be impossible to separate in a real deployment, the split loses its main benefit.
