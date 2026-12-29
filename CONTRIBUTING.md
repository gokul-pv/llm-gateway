# Contributing

## Set up

You need [uv](https://docs.astral.sh/uv/) and, for the full spending-cap tests,
PostgreSQL. See [the setup guide](docs/guides/setup.md).

```bash
uv sync
uv run pre-commit install
```

## Make a change

1. Start a short branch from `main`, such as `feat/gemini-streaming` or `docs/threat-model`.
2. Do one task, with about 400 lines of product code at most. Add a test that fails without your change.
3. Run the checks:

   ```bash
   uv run ruff check . && uv run ruff format --check . && uv run mypy backend experiments && uv run pytest
   ```

4. Commit using [Conventional Commits](https://www.conventionalcommits.org):
   `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `build:`, `ci:` or `chore:`.
   Make small commits: one logical step each, and the checks pass after every one.
5. Open a pull request. `main` must always work, so CI has to pass before merging.
6. Merge with **Create a merge commit**, so that the small commits stay. For a short history with
   one line per pull request, use `git log --first-parent main`.

If CI fails on `main`, repairing it comes before any new work.

## Who reviews

Agents write most of the code, and agents review it: the coordinating session reads what the other
sessions wrote and runs the checks again. Its own changes get only its own review. The owner reads
only the places named in the pull request, those about keys, money and login, and writes a comment
there. **So no person has read every line.** Pull requests 1 to 7 have no recorded review at all.

## Rules

- Never commit a real key. Tests use values such as `fake-key`.
- Explain a big decision in [docs/decisions](docs/decisions/README.md), and say whether a person or an agent made it.
- Write in simple English. Explain a technical term the first time you use it.
- Record changes that users notice in [CHANGELOG.md](CHANGELOG.md).

Versions follow [Semantic Versioning](https://semver.org).
