# Set up the project

You can sign in with GitHub and make gateway keys, but there is no web page yet, and no way to add a
provider key. This gets the tests and the two programs running.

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
removes only that one. A test run also makes a few database users with such names, and removes them too. Never name a production server: the tests put load on it.

The compatibility test downloads OpenAI's API definition once (about 6 MB) and checks it against a fixed hash.

## Run the backend

Make a new, empty database, and name it in a setting. Every setting starts with
`LLM_GATEWAY_`. A missing, wrong or misspelled one stops the program at once.

```bash
createdb llm_gateway_dev
export LLM_GATEWAY_DATABASE_URL="postgresql:///llm_gateway_dev?host=/tmp"
uv run python -m backend.migrations.run upgrade head
```

You now own the tables, so you could also change the audit log. The programs must not be able to.
Make a separate database user for them. It belongs to your whole Postgres server, so use a new name
and give it nothing else to do:

```bash
createuser llm_gateway_app
uv run python -m backend.migrations.run rights llm_gateway_app
export LLM_GATEWAY_DATABASE_URL="postgresql://llm_gateway_app@/llm_gateway_dev?host=/tmp"
```

For database changes, use your own address again. **Repeat the `rights` step after every change:**
a new table is closed to the programs until then. On a real server, give the user a password
(`createuser --pwprompt`). The control API does not start with a user who can change the audit log.
**The gateway does not check this yet**, so give it the same address.

The control API also needs to know its own address, and our app's registration at GitHub
([see below](#sign-in-with-github)). To see it start, any text will do for the last two:

```bash
LLM_GATEWAY_PUBLIC_URL="http://127.0.0.1:8001" \
LLM_GATEWAY_GITHUB_CLIENT_ID="fake-id" \
LLM_GATEWAY_GITHUB_CLIENT_SECRET="fake-secret" \
  uv run uvicorn backend.control.app:app --port 8001
```

Give these three to the control API only. The gateway and the database changes refuse to run with them.

The gateway also needs the half of the key pair that opens provider keys. Make one, and give it to
the gateway only: the control API and the database changes refuse to run with it.

```bash
LLM_GATEWAY_DECRYPTION_KEY="$(uv run python -m backend.shared.keys)" \
  uv run uvicorn backend.gateway.app:app --port 8002
```

This makes a new key at every start, which is enough for a look. Stored provider keys open only
with the key they were locked for. Both programs answer `GET /health`: 200 when they reach
the database, otherwise 503. To undo the last database change, use `downgrade -1`. This
deletes the data in the tables it removes. Undoing change 0004 also deletes the cancelled gateway keys,
because without that change they would work again.

## Sign in with GitHub

You need your own *OAuth app*, which is GitHub's name for a program that people sign in to. It is
free ([GitHub's guide](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/creating-an-oauth-app),
checked 2026-12-28):

1. On GitHub, open **Settings > Developer settings > OAuth apps > New OAuth App**.
2. Homepage URL: `http://127.0.0.1:8001`
3. Authorization callback URL: `http://127.0.0.1:8001/login/github/callback`
4. Leave **Enable Device Flow** off. **Expire user access tokens** can stay on.
5. Register it, then make a client secret on the app's page.

Start the control API with the client id and the client secret instead of the fake values. Never put the
secret in a file of this repository. Then open `http://127.0.0.1:8001/login/github`, exactly like this and
not with `localhost`: the address must be the same as in `LLM_GATEWAY_PUBLIC_URL`. After login you see
the id of your workspace.

For a real server use a second OAuth app and an `https://` address.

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
| `this database user can change the audit log` | You started the control API as the owner of the tables. Use the [separate user](#run-the-backend) |
| `permission denied for table` or `InsufficientPrivilegeError` | The programs' user has no right to a table. Repeat the `rights` step |
| `TooManyConnectionsError` in a cap test | The cap did not break. These tests start four gateways, and each keeps 10 connections open. A Postgres allows 100 by default, so do not run them twice at the same time on one server |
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
