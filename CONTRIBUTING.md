# Contributing

## Set up

You need [uv](https://docs.astral.sh/uv/) and, for the full spending-cap tests,
PostgreSQL. See [the setup guide](docs/guides/setup.md).

```bash
make setup
uv run pre-commit install
```

## Make a change

1. Start a short branch from `main`, such as `feat/gemini-streaming` or `docs/threat-model`.
2. Do one task, with about 400 lines of product code at most. Add a test that fails without your change.
3. Run the checks:

   ```bash
   make check test
   ```

4. Commit using [Conventional Commits](https://www.conventionalcommits.org):
   `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `build:`, `ci:` or `chore:`.
   Make small commits: one logical step each, and the checks pass after every one.
5. Open a pull request. `main` must always work, so CI has to pass before merging.
6. Merge with **Create a merge commit**, so that the small commits stay. For a short history with
   one line per pull request, use `git log --first-parent main`.

If CI fails on `main`, repairing it comes before any new work.

## Who reviews

Agents write most of the code, and agents review it. Usually that is the same session that wrote it,
so it is a second look and not an independent one. The owner reads the
places named in the pull request, those about keys, money and login, when there is time, and then
writes a comment there. **A pull request without a comment from the owner was not reviewed by a person.**
Pull requests 1 to 12 have none. No person has read every line.

## Rules

- Never commit a real key. Tests use values such as `fake-key`.
- Explain a big decision in [docs/decisions](docs/decisions/README.md), and say whether a person or an agent made it.
- Dependabot, GitHub's update tool, only proposes package updates. Nothing merges by itself: the owner
  decides. A normal update waits until the version is 7 days old, and needs green checks. A security
  fix may come earlier, after reading its release notes.
- Write in simple English. Explain a technical term the first time you use it.
- **A database change may only add things**, such as a table or a column that may be empty. While a new version
  goes out, the old one still runs on the changed database, and it must also work after going back. To remove or
  rename something, first release a version that no longer uses it, and take it away in a later one.
- Record changes that users notice in [CHANGELOG.md](CHANGELOG.md).

Versions follow [Semantic Versioning](https://semver.org).
