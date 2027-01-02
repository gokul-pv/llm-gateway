# Changelog

This file follows [Keep a Changelog](https://keepachangelog.com) and
[Semantic Versioning](https://semver.org).

## Unreleased

### Added

- Plan: scope, targets, architecture, threat model, decisions and milestones.
- Experiments for added delay, spending caps and OpenAI compatibility.
- Five security demos based on real incidents.
- Plan for failover to a backup provider, an audit log and cost per app.
- Measurement of how long a reservation takes in Postgres.
- Order of work for the MVP, with rules for sessions that work at the same time.
- Plan for limits on use and for deleting an account, because anyone can sign up.
- Backend base: control API and gateway start, check their settings and report their health.
- Database changes that can be applied and undone, with tables for workspaces and keys.
- First complete call: gateway key, spending cap, OpenAI-compatible provider, streaming.
- Provider keys are locked with a key pair and tied to their owner.
- Sign in with GitHub, with sessions that end after a day or at once with a logout.
- Every route of the control API needs a login, unless it is on a short public list.
- The key encryption is checked with the official test values of its standard.
- Requests with tools, sampling settings, text parts and output formats.
- Errors in OpenAI's shape for everything the gateway answers.
- Limits on the size and time of a request.
- Gateway keys: make one for each app, list them and cancel them.
- An audit log for gateway keys, which the running programs cannot change or delete.
- The programs use a database user of their own; the control API does not start as the owner of the tables.
- Provider keys: add, replace and remove them, free or paid with a cap. Removing a key does not reset its spending.
- Gemini, both directions: text, streams, tools, JSON and errors. Tested with recorded answers of the real Gemini.
- A record of every call: app, provider, model, status, delay, tokens and cost. Never the text.
- Provider keys marked free make calls without a price and a cap. The gateway cannot protect a key that is wrongly marked free.
- NVIDIA, Groq, OpenRouter and W&B Inference, built from their documents. An app can name any of their models.
- A guide to providers, models and fields. A field that a provider does not support is refused before it costs anything.
- `GET /v1/models` lists the models an app can use.
- A silent stream gets a line every 15 seconds, so that proxies keep the connection open.
- Each call keeps what the provider says about its own limits.
- One command records real answers of any provider for the tests.
- Prices with a start date and a source, also for cached input and long requests. The highest possible one is reserved.
- A user can enter a price for a model that is not in the list.
- A cap starts again each month. A call belongs to the month in which it started.
- Calls that nobody finished are charged after 15 minutes. If a call was only slow, its real cost replaces that.
- A call costs nothing if the provider was not reached, or if the provider says that it does not bill it.
- A user can choose a backup from another provider for a model. It gets the call if the first provider fails before it answers.
- The header `X-Gateway-Model` says which model answered.
- A web page: sign in, keys and caps, models and prices, backups, spending and calls, cost of each app, list of changes, and deleting the account. In light and dark.
- `GET /usage` gives the numbers of the dashboard for today, 7 days, this month or last month.
- A strict content security policy on every answer of the control API.
- Postgres itself keeps customers apart, also if a query forgets to.
- Delete an account with everything in it. Only a random number and the time stay.
- Limits on running calls, changes in a day and sign-ins.
- A test of the whole path of a new user, with every provider.
- Recorded real answers of NVIDIA, Groq, OpenRouter and W&B Inference are replayed as tests.
- A test of the limit for input tokens with the tokenizers of three open model families.
- Weekly pull requests for package and CI updates. A new version must be 7 days old first.
- A page with every call, the newest first: model, app, status, times, tokens, cost, and what went wrong. It can show one model, one app or only errors.
- The time until the last piece of an answer is stored for each new call.
- The page Rate limits: how close each model came to the limits of its provider in the last 24 hours, in the provider's own numbers.
- The page Metrics: calls by result, and calls and tokens of each model, for the last 30 minutes, 6 hours, 24 hours or 7 days.
- The page shows who is signed in: photo, name, username and email from GitHub. Everybody has to sign in once more, and GitHub asks for one more permission.
- A switch for light and dark. The page follows the system until somebody uses it.
- The page Rate limits says what each provider publishes about its limits, because most of them send no numbers with an answer.
- Rate limits that a provider does not send, such as those of Gemini, can be entered on that page. It compares them with the calls through the gateway.
- A Makefile with the common commands, which CI calls too.
- A picture of which key does what, traced through one call.
- A small container image for both programs, and a Helm chart for any Kubernetes cluster. One command starts a test cluster with pretend providers.
- Images are scanned and signed after each merge. The cluster refuses any other image.
- Optional numbers for Prometheus and a trace for each call, off by default. They hold no text, key or name.
- The chart can bring Prometheus, Grafana and Jaeger, with a dashboard and five alerts.
- A new version of the gateway is checked by its own numbers, and a bad one goes away by itself.
- The gateway can let AWS KMS open its decryption key at the start.
- Files to run on AWS for some hours and to remove everything again: Terraform, scripts, workflows and a guide. Not run on AWS yet.
- For the test day on AWS: a timetable, a script that restores a backup and proves the data, and the load test beside the product. Not run on AWS yet.
- Load and failure tests in the test cluster, with their raw results, and a guide for leaked keys.

### Changed

- The page Usage shows one calendar month, back to the first call, in two views: what it cost, and how many calls and tokens. Each day is split by model. The periods "Today" and "7 days" are gone; the logs show single calls.
- A new look for the web page, with its own sign-in page, fonts from our own address, and the pages grouped under Dashboard, Keys and Models. "Overview" is now "Usage", and "Models" is "Prices"; old addresses still work.

### Fixed

- The chart can be installed without monitoring.
- Deleting an account while its calls run no longer makes the two wait for each other.
- The models of NVIDIA are listed, on the page and for apps with a free key. They were missing because NVIDIA publishes no prices.
- The bar of a cap no longer begins with a green dot.
- When one copy of the gateway has all its connections to providers in use, a further call waits at most 10 seconds and not 300. It then gets a clear error and costs nothing.
- On a phone, the page Backups was wider than the screen once there was a backup.
- An answer that the gateway cannot read is an error now. It went to the app as it was, and could contain the provider key.
- The gateway no longer writes full addresses into its log, and no error repeats a strange name.
- A clear message when OpenRouter does not know a model, or when no seller supports every field of a call.
- The command that records answers kept some of them in a form that is not JSON, and then stopped.
- A stream that fails before its first piece is a proper error now, and not a stream that breaks.
- Tests wait until Postgres accepts work, not only until its port is open.
- The tests that kill a gateway no longer depend on the speed of the computer.
- The secret scan in CI covers the whole history and fails when the scan itself fails.
