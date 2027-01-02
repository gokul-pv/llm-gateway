# 27. How a new version goes out, and what may run

- **Date:** 2026-12-31
- **Decided by:** Human (project owner) chose the tools and the steps: one copy, a check, half, all. The agent chose the details
- **Status:** Accepted. Built; tested on a cluster on the development server. `make cluster-update` tries a good and a bad version there while calls arrive

## Question

A bad version must not reach everybody, an update must not break a stream, and nobody may slip in a program of
their own. How, without a system that is hard to run?

## Decision and evidence

| Part | Decision | Why |
|---|---|---|
| Steps | [Argo Rollouts](https://argo-rollouts.readthedocs.io/en/stable/): one of four copies, check, half, check, all | Without a program that divides the traffic, the share of calls follows the number of copies |
| Check | Under 5% of the new version's calls may end with an error of the gateway or the database. Fewer than 20 calls in 90 seconds: it waits for a person | Too few calls prove nothing. Wrong SQL shows up as a database error |
| Autoscaler | It points at the `Rollout`, and the chart names no number of copies | [Argo's way](https://argo-rollouts.readthedocs.io/en/stable/features/hpa-support/). With a number in the chart, each update would undo the autoscaler |
| Ready | A copy opens its port only after it reached the database. Later checks look only at the port | If each copy asked the database all the time, all would leave at once when it is down, and callers would lose the clear 503 |
| Stop | A copy that stops takes no new calls and gets 10 minutes to finish its streams | A longer stream is cut and charged in full, as always when the end is unknown |
| Database | Changed before the new version starts, by a job with the owner's rights | The old version still runs, so a change may only add things |
| Images | [Kyverno](https://kyverno.io/docs/policy-types/image-validating-policy/) lets only images start that our own workflow signed on `main` | The signature names the workflow. There is no key that could be stolen |
| Pretend providers | In a second image that is never published | In the product, such a swap could send people's keys to another address |

(Outside facts checked on 2026-12-31.)

## What it costs us

- If Kyverno does not answer, no new copy starts. Running ones go on.
- In the first seconds after the very first installation the rule for images is not active yet.
- The gateway may reach every address on the internet on port 443, because providers do not promise fixed ones.
  Internal addresses are closed.
- The control API has one copy, because it counts sign-ins in its own memory.

## What would change our mind

More than a few gateway copies, or a need to send 1% of the calls to a new version. Then something has to divide the traffic.
