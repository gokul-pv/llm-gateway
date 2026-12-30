# 19. How the cost of a call is counted

- **Date:** 2026-12-29
- **Decided by:** Agent (Claude), open to challenge by the owner. The owner decided that a cap is for a
  month, and that a user can choose any model of a provider
- **Status:** Accepted. Built and tested against a pretend provider. No real bill was compared yet (task 3.6)

## Question

A cap holds only if the price is right, if a new month begins cleanly, and if calls with an unknown end
are counted. Where do prices come from, and what does a call cost when something goes wrong?

## Options

| Question | Chosen | Not chosen |
|---|---|---|
| Where prices live | **A file in the repository**, with a start date, a source and the day we checked it. The owner loads it with one command | Reading prices from the internet while running: a mistake there could open every cap |
| A new price | **A new line.** A line that was loaded is never changed | Changing the old one: a cost of the past could not be explained |
| Input from the provider's cache, input written to it, long requests | **Each has its own price** | One price: OpenAI's main models cost twice as much above 272,000 input tokens |
| What we reserve | **The highest rate that is possible** for this call | The normal rate: a call could cost more than we reserved |
| A model that we do not know | **The user enters a price**, and we keep every price they entered. Ours always wins | Refusing it: the owner wants every model to be usable |
| When a month begins | **At midnight in UTC,** when the first call of the month reserves | A program that empties all budgets at midnight: until it has run, caps would be wrong |
| A call over midnight | **Counts in the month in which it started** | In the month in which it ended: it was never checked against that cap |
| A call without an end | **Charged in full after 15 minutes.** If it was only slow, its real cost replaces that later | Released: the provider may have billed it |
| A call that the provider refused | **Free only if the provider's documents say so** | Always free: that is a guess with the user's money |

## Evidence

**What the providers say about refused calls** (all checked 2026-12-29):

| Provider | Free | Source |
|---|---|---|
| Gemini | Every answer with status 4xx or 5xx | [Billing](https://aistudio.google.com/docs/billing) |
| OpenRouter | An attempt that ends with an error | [Pricing, questions](https://openrouter.ai/pricing) |
| OpenAI, Groq, NVIDIA, W&B Inference | We found no statement, so a refusal is charged in full. Exception: 401, because an unknown key has no owner whom somebody could bill | - |

If no connection was opened, nothing was sent, and the call is free for every provider.

**Prices** come from the pages named in each line of [`prices.csv`](../../backend/migrations/prices.csv).
OpenRouter publishes its prices for programs, and
[a small script](../../backend/migrations/openrouter_prices.py) adds the changed ones. NVIDIA publishes none.
A model that also costs something else, such as a search or a fixed amount for each call, gets no price.

**A mistake that a test found:** if a slow call ended at the same moment as it was given up, Postgres refused
to write its real cost, and the user paid the whole reservation. The gateway now asks a second time.

**Tested:** months with a clock that the test sets, 40 calls at the moment of the change, two gateways at the
same time, a killed gateway, and every rule above. We broke 33 of these rules one by one. Seven were
missed at first, and we wrote or sharpened tests for six of them. The seventh is the order of price steps, which
Postgres happens to return sorted anyway.

## What it costs us

- **The cap is only as right as the price.** Prices are from one day, and somebody has to check them again.
- **A user's own price can be wrong,** and then the cap is wrong. The page has to say so.
- From 12 January 2027, Google takes more for input that it writes to its cache, but its answer does not say how
  much that was. We then count all input that was not read from the cache at the higher price. The real bill can be lower.
- The same is true for OpenRouter when a seller is cheaper than the price in our list. We charge the higher number
  of the two: our price, or the cost that OpenRouter reports.
- A refused call at OpenAI costs the full reservation. That can use up a small cap without a real cost.
- If a call from last month costs more than its reservation, last month's cap was exceeded, and no new call
  is refused for that.
- The start dates are days in UTC. Providers do not say which time zone they mean.

## What would change our mind

A statement by OpenAI, Groq, NVIDIA or W&B about refused calls: then one setting for the provider changes.
A real bill that differs by more than 1% (task 3.6).
