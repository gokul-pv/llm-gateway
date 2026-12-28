# Rules for coding agents

An LLM gateway: many providers behind one OpenAI-compatible endpoint, with spending caps
that hold. **There is no product code yet**, only a plan and experiments.

## Read first

- What we build: `docs/product/scope.md`. Next task: `docs/product/milestones.md`.
- How it works: `docs/architecture/overview.md` and `failures.md`.
- Why: `docs/decisions/README.md`. Do not reverse a decision silently; write a new record.
- Anything that touches a provider key: `docs/security/threat-model.md`.

## Commands

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run mypy experiments
uv run pytest
uv run python -m experiments.delay.run   # about 2 minutes; run nothing else meanwhile
uv run python -m experiments.cap.speed   # about 1 minute; run nothing else meanwhile
```

## Never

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

## Always

- Read a request once, into one strict object.
- Add a test that fails without your change.
- Say what you did not check. Mark things as planned, built or tested.
- Record a big decision, with "Agent" as the one who decided.
- Link an outside fact to its source, with the date you checked it.
- Use simple English and explain a technical term the first time.

`experiments/security/**/vulnerable.py` is unsafe on purpose. Never copy from it, and do not "fix" it.
