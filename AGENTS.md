# Rules for coding agents

An LLM gateway: many providers behind one OpenAI-compatible endpoint, with spending caps
that hold. The product is in `backend/`: complete calls to an OpenAI-compatible provider, and
sign-in with GitHub. Both are tested only against pretend services. There is no web page and no
way to add a key yet. `experiments/` holds the tests behind the design, not product code.

## Read first

- What we build: `docs/product/scope.md`. Next task: `docs/product/milestones.md`.
- How it works: `docs/architecture/overview.md` and `failures.md`.
- Why: `docs/decisions/README.md`. Do not reverse a decision silently; write a new record.
- Anything that touches a provider key: `docs/security/threat-model.md`.

## Commands

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run mypy backend experiments
uv run pytest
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
need. Add an interface when the second implementation arrives. This never excuses a missing
test, security control, clear error or audit entry.

## Parallel sessions

`docs/product/milestones.md` shows which tasks can run at the same time.

1. One session, one worktree, one branch, one task. Start from the latest `main`.
2. Change only the files your task names. These belong to the coordinating session: `pyproject.toml`, `uv.lock`, `.github/`, `AGENTS.md`, `CHANGELOG.md` and `docs/product/`. Need a change there? Say so instead of making it.
3. Only one open branch at a time may add a database change.
4. No load or speed test while another session is working. On a named Postgres server, run the cap tests only once at a time: together, two runs use up its connections, also for the owner's other programs.
5. Start no new task while two branches wait for the owner's review, or while CI fails on `main`. A failure on `main` is repaired first, also when the next run passes by itself: an unreliable test hides real mistakes.
6. One pull request holds one task, with its small fixes, documents and test evidence. More than about 400 lines of product code, without tests: split it, or say why not.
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
