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
sessions wrote and runs the checks again. Its own changes get only its own review. The owner reads the
places named in the pull request, those about keys, money and login, when there is time, and then
writes a comment there. **A pull request without a comment from the owner was not reviewed by a person.**
Pull requests 1 to 8 have none. No person has read every line.

## Rules

- Never commit a real key. Tests use values such as `fake-key`.
- Explain a big decision in [docs/decisions](docs/decisions/README.md), and say whether a person or an agent made it.
- Packages are updated only on purpose, by the owner's decision. No tool proposes updates by itself.
  The daily CI run (`uv audit`) reports known security problems in the versions we use, and
  `exclude-newer` in `pyproject.toml` keeps out versions younger than 7 days.
- Write in simple English. Explain a technical term the first time you use it.
- Record changes that users notice in [CHANGELOG.md](CHANGELOG.md).

Versions follow [Semantic Versioning](https://semver.org).
