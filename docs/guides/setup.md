# Set up the project

There is no login or page to add keys yet. This gets the tests and the two programs running.

## You need

- [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs the right Python.
- PostgreSQL, for the complete spending-cap tests. We expect any supported version to work, but have not tested this yet. `initdb` and `postgres` must be on your `PATH`.

## Steps

```bash
uv sync
uv run pytest
```

The Postgres tests run only when you ask for them:

```bash
REQUIRE_POSTGRES=1 uv run pytest
```

They start their own empty Postgres in a temporary folder and remove it afterwards.
They do not touch a Postgres that you already run.

If a new Postgres cannot start, for example in a coding agent's sandbox, name a running server:

```bash
POSTGRES_SERVER="postgresql:///postgres?host=/tmp" uv run pytest
```

Each test then makes a new database with a random name, `llm_gateway_test_...`, and
removes only that one. Never name a production server: the tests put load on it.

The compatibility test downloads OpenAI's API definition once (about 6 MB) and checks it against a fixed hash.

## Run the backend

Make a new, empty database, and name it in a setting. Every setting starts with
`LLM_GATEWAY_`. A missing, wrong or misspelled one stops the program at once.

```bash
createdb llm_gateway_dev
export LLM_GATEWAY_DATABASE_URL="postgresql:///llm_gateway_dev?host=/tmp"
uv run python -m backend.migrations.run upgrade head
uv run uvicorn backend.control.app:app --port 8001
```

The gateway also needs the half of the key pair that opens provider keys. Make one, and give it to
the gateway only: the control API and the database changes refuse to run with it.

```bash
LLM_GATEWAY_DECRYPTION_KEY="$(uv run python -m backend.shared.keys)" \
  uv run uvicorn backend.gateway.app:app --port 8002
```

This makes a new key at every start, which is enough for a look. Stored provider keys open only
with the key they were locked for. Both programs answer `GET /health`: 200 when they reach
the database, otherwise 503. To undo the last database change, use `downgrade -1`. This
deletes the data in the tables it removes.

## Before your first commit

```bash
uv run pre-commit install
```

From then on, each commit is checked for secrets, formatting, code problems, types and
the form of its message.

## If something goes wrong

| Message | Do this |
|---|---|
| `Postgres cannot start here` | Read the reason after it. Often `initdb` is not on the `PATH` |
| `no free shared-memory slot` | See [below](#no-free-shared-memory-slot) |
| `set GLC_PATH to a glc checkout` | Nothing. These tests compare with another project and are optional |
| `invalid peer certificate` during `uv sync` | Your network may replace certificates. Point `SSL_CERT_FILE` to your certificate file. Do not switch checking off |

### A copy on GitHub

Create the GitHub repository with the **SHA-1** object format. This repository uses SHA-1,
and with SHA-256 the first push fails: `the receiving end does not support this
repository's hash algorithm`.

### No free shared-memory slot

Every Postgres server needs one small piece of shared memory, and macOS allows only a
few in total. Crashed programs can leave theirs behind. To see the limit and what is
in use:

```bash
sysctl kern.sysv.shmmni; ipcs -m -a
```

`NATTCH` is the number of programs using a piece. A piece with 0 is probably left over.
Before removing one with `ipcrm -m <ID>`, check that the program that made it (`CPID`)
is no longer running. A restart of the computer also clears them all.
