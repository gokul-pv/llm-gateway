# Rules for coding agents

An LLM gateway: many providers behind one OpenAI-compatible endpoint, with spending caps
that hold. The product is in `backend/`: complete calls to OpenAI-compatible providers and to Gemini,
sign-in with GitHub, and an API to manage keys. Each call is recorded with its cost, never its text. A
key marked free has no cap. Every provider except OpenAI is tested with recorded real answers. `frontend/` is the web page, which the control API serves. `deploy/` holds the container, the Helm chart and a test cluster. `experiments/` holds the tests behind the design, not product code.

## Read first

- What we build: `docs/product/scope.md`. Next task: `docs/product/milestones.md`.
- How it works: `docs/architecture/overview.md` and `failures.md`.
- Why: `docs/decisions/README.md`. Do not reverse a decision silently; write a new record.
- Anything that touches a provider key: `docs/security/threat-model.md`.

## Commands

```bash
make            # lists all commands; CI calls the same ones
make setup check
make test       # in a sandbox: POSTGRES_SERVER=... make test, never without it
make test-page  # builds the page; needs a browser, see docs/guides/setup.md
make cluster    # only on the development server, see docs/guides/cluster.md. What an alert means: docs/guides/alerts.md
# AWS: docs/guides/aws.md. Never run deploy/aws/*.sh or terraform apply without the owner's approval
uv run python -m experiments.delay.run   # about 2 minutes; run nothing else meanwhile
uv run python -m experiments.cap.speed   # about 1 minute; run nothing else meanwhile
```

## Never

- Read an environment variable anywhere except through `backend/shared/settings.py`.
- Put a real key in code, tests, logs, errors, a URL or a commit. Use `fake-key`.
- Build SQL from text. Pass values separately.
- Take a cost, an identity or a provider address from the caller.
- Send a paid call without a reservation, or let it through when the cap cannot be checked.
- Use `float` for money. Use whole nano-dollars.
- Make a cut-off stream look finished. No `[DONE]` after an error.
- Weaken a test or a pinned version to make a check pass.
- Create a cloud resource, use a real key, push or publish without the owner's approval.
- Set `REQUIRE_POSTGRES=1` inside a sandbox. Each blocked start can leave a shared-memory slot behind, until no Postgres can start on the whole computer. Set `POSTGRES_SERVER` instead (see `docs/guides/setup.md`), and never touch a database you did not create.
- Install or run Docker or Kubernetes on the laptop; it has too little memory. That work runs on the owner's development server.

## Build only what is needed now (YAGNI)

Write the least code that passes the task's check. No layer, setting or table for a future
need. Use a design pattern only where two or more cases exist today, and name it in
`docs/architecture/overview.md`. A new OpenAI-compatible provider is one entry in `PROVIDERS`. This never excuses a missing
test, security control, clear error or audit entry.

## How we work

One session at a time, in the order of `docs/product/milestones.md`. The owner decides if there are ever more.

1. One branch for one theme. Start from the latest `main`, or from the branch before if that one waits for the owner.
2. Change only what your task needs.
3. Only one open branch at a time may add a database change.
4. No load or speed test while something else is running. On a named Postgres server, run the cap tests only once at a time: together, two runs use up its connections, also for the owner's other programs.
5. Start no new task while CI fails on `main`, or while two branches wait for the owner, unless the owner says so. A failure on `main` is repaired first, also when the next run passes by itself: an unreliable test hides real mistakes.
6. One pull request holds one theme, with its small fixes, documents and test evidence. More than about 400 lines of product code, without tests: split it, or say why not.
7. Inside that pull request, make small commits. Each holds one logical step with its tests, and the checks pass after each one.
8. Before you report, run what CI runs. Tests may run in groups, but `uv run pytest --collect-only` must pass for all of them together.
9. End with the text for the pull request and a list of what you did **not** check. Name at most three places about keys, money or login that the owner should read, what could go wrong there, and one question the owner should be able to answer. The owner pushes, comments and merges.
10. In a test, wait for the event and not for a fixed time. Never repair an unreliable test with a longer wait or a retry.

## Always

- Read a request once, into one strict object.
- Add a test that fails without your change.
- Say what you did not check. Mark things as planned, built or tested.
- Record a big decision, with "Agent" as the one who decided.
- Link an outside fact to its source, with the date you checked it.
- Use simple English and explain a technical term the first time.

`experiments/security/**/vulnerable.py` is unsafe on purpose. Never copy from it, and do not "fix" it.
