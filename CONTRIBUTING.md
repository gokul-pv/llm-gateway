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
2. Make one change. Add a test that fails without it.
3. Run the checks:

   ```bash
   uv run ruff check . && uv run ruff format --check . && uv run mypy backend experiments && uv run pytest
   ```

4. Commit using [Conventional Commits](https://www.conventionalcommits.org):
   `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `build:`, `ci:` or `chore:`.
5. Open a pull request. `main` must always work, so CI has to pass before merging.

## Rules

- Never commit a real key. Tests use values such as `fake-key`.
- Explain a big decision in [docs/decisions](docs/decisions/README.md), and say whether a person or an agent made it.
- Write in simple English. Explain a technical term the first time you use it.
- Record changes that users notice in [CHANGELOG.md](CHANGELOG.md).

Versions follow [Semantic Versioning](https://semver.org).
