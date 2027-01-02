# Set up the project

You can sign in with GitHub and do everything on the web page.
This gets the tests and the two programs running.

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

The tests of the web page use a real browser. Without the built page or the browser they are skipped, and
`REQUIRE_BROWSER=1` turns that into a failure. This downloads a Chromium (about 100 MB) and runs them:

```bash
uv run playwright install --only-shell chromium
REQUIRE_BROWSER=1 REQUIRE_POSTGRES=1 uv run pytest backend/tests/test_browser.py
```

In a sandbox where the browser cannot start, `CHROMIUM` can name an installed one that then runs as a single process.

The compatibility test downloads OpenAI's API definition once (about 6 MB) and checks it against a fixed hash.

## Run the backend

Make a new, empty database, and name it in a setting. Every setting starts with
`LLM_GATEWAY_`. A missing, wrong or misspelled one stops the program at once.

```bash
createdb llm_gateway_dev
export LLM_GATEWAY_DATABASE_URL="postgresql:///llm_gateway_dev?host=/tmp"
uv run python -m backend.migrations.run upgrade head
uv run python -m backend.migrations.run prices load
```

The second command puts the prices of [`prices.csv`](../../backend/migrations/prices.csv) into the database.
Repeat it after every update of that file.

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
(`createuser --pwprompt`). Neither program starts with a user who can change the audit log.

Provider keys are locked with a key pair: one half locks, the other opens. Make a pair:

```bash
uv run python -m backend.shared.keys
```

It prints two lines, `LLM_GATEWAY_DECRYPTION_KEY=...` and `LLM_GATEWAY_ENCRYPTION_KEY=public-...`. **Keep
them:** stored provider keys open only with the pair they were locked with. The first is secret and belongs
to the gateway only. The second belongs to the control API. Each program refuses the other's half.

Build the web page. You need Node 24 and pnpm. The control API serves the finished files, and says so in
its log if there are none. Start it again after each build:

```bash
(cd frontend && pnpm install --frozen-lockfile && pnpm build)
```

The control API also needs to know its own address, the gateway's address, which it shows to people, and our app's registration at GitHub
([see below](#sign-in-with-github)). To see it start, any text will do for the GitHub settings:

```bash
LLM_GATEWAY_ENCRYPTION_KEY="public-..." \
LLM_GATEWAY_PUBLIC_URL="http://127.0.0.1:8001" \
LLM_GATEWAY_GATEWAY_URL="http://127.0.0.1:8002" \
LLM_GATEWAY_GITHUB_CLIENT_ID="fake-id" \
LLM_GATEWAY_GITHUB_CLIENT_SECRET="fake-secret" \
  uv run uvicorn backend.control.app:app --port 8001
```

Give these five to the control API only. The gateway and the database changes refuse to run with them.

The gateway gets the half that opens:

```bash
LLM_GATEWAY_DECRYPTION_KEY="..." \
  uv run uvicorn backend.gateway.app:app --port 8002
```

On AWS, `LLM_GATEWAY_LOCKED_DECRYPTION_KEY` and `LLM_GATEWAY_KMS_KEY` replace this setting: the half is then
locked by AWS KMS ([why](../decisions/0026-kms-opens-the-key-once.md)). The gateway accepts exactly one of the two ways.

Both programs answer `GET /health`: 200 when they reach
the database, otherwise 503. To undo the last database change, use `downgrade -1`. This
deletes the data in the tables it removes. Undoing change 0004 also deletes the cancelled gateway keys,
because without that change they would work again. Undoing change 0005 keeps the costs of removed provider
keys, but forgets which keys were marked free. After change 0016, everybody has to sign in again.

### Numbers and traces

Both programs can show how they run. This is off unless you set it, and never holds a text, a key or a name
([decision 25](../decisions/0025-telemetry.md)):

| Setting | What it does |
|---|---|
| `LLM_GATEWAY_METRICS_PORT` | A port of its own with numbers for Prometheus, for example `9464`. It listens on every address of the computer and asks for no password, so never open it to the internet. Each program needs another port |
| `LLM_GATEWAY_TRACES_URL` | Where the gateway sends traces, for example `http://127.0.0.1:4318` for a [Jaeger](https://www.jaegertracing.io/docs/latest/getting-started/) on your computer. A trace shows the steps of one call and how long each took. The control API accepts the setting, but has no steps to show yet |
| `LLM_GATEWAY_VERSION` | The version that the numbers and traces name |

### Shorter, with make

`make` lists the commands. `make migrate` does the database change, the prices and the rights in one step,
with your own address in `LLM_GATEWAY_DATABASE_URL`. `make dev` runs both programs. It reads their settings
from two files outside the repository, one line `NAME=value` for each setting:

- `~/.config/llm-gateway/control.settings`: the database address and the five settings of the control API
- `~/.config/llm-gateway/gateway.settings`: the database address and `LLM_GATEWAY_DECRYPTION_KEY`

Other places: `make dev CONTROL_ENV=... GATEWAY_ENV=...`. Only you should be able to read them (`chmod 600`).

## On a server

A container and a Helm chart are built, and run on a [test cluster](cluster.md). The files for AWS are written, and nothing has run there yet: see [the guide](aws.md).
On 2026-12-31 both programs ran behind a small HTTPS test proxy on a laptop: sign-in, streams, the address of
the caller and a stop in the middle of a stream worked. For the real setup this means:

- Something in front of the programs must do HTTPS. On AWS that is
  CloudFront, which brings an address of its own. Outside `localhost` and `127.0.0.1` the control API accepts only `https://` addresses.
- The control API must be told to trust the load balancer's address (`--forwarded-allow-ips`, see
  [the account](#the-account)). Otherwise all people share one limit for sign-ins.
- While a single gateway restarts, running streams finish, but new calls fail. Two copies avoid that.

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
secret in a file of this repository. Then open `http://127.0.0.1:8001/`, exactly like this and
not with `localhost`: the address must be the same as in `LLM_GATEWAY_PUBLIC_URL`.

GitHub asks people to agree that we read their email addresses. You set nothing for this at the OAuth app. Who
refuses can still sign in; the page then shows no email.

For a real server use a second OAuth app and an `https://` address.

## Add a provider key

The page does all of this for you. It uses these routes, and a program can use them too, with your session
cookie and an `Origin` header with the public address. All bodies are JSON:

| Request | Body | What happens |
|---|---|---|
| `GET /provider-keys` | | Lists your keys, also removed ones, with cap and spending |
| `POST /provider-keys` | `{"provider": "openai", "key": "...", "free": false, "cap_nanos": 5000000000}` | Adds a paid key with a cap of $5 |
| `POST /provider-keys/{id}/replace` | `{"key": "..."}` | A new key. Cap and spending stay |
| `POST /provider-keys/{id}/cap` | `{"free": false, "cap_nanos": 9000000000}` or `{"free": true}` | Another cap, or free |
| `POST /provider-keys/{id}/remove` | | Removes the key. Its costs stay |

- Caps are whole nano-dollars, billionths of a dollar.
- **A cap is for one calendar month.** It starts again on the first day of the month at 00:00 UTC.
- **Mark a key as free only if the provider can never charge for it.** Its calls have no spending cap and
  need no price. The gateway records them at no cost and cannot notice a mistake: if the provider does charge,
  nothing here stops it. If you are not sure, mark the key as paid.
- Adding a removed provider again continues with the old spending.
- If a key leaked, also cancel it at the provider. We can only forget it. [All steps](leaked-keys.md).

## Models and prices

| Request | Body | What happens |
|---|---|---|
| `GET /models` | | Lists the models that we know, with their prices and sources, and your own. Without prices if the provider publishes none |
| `POST /own-prices` | `{"provider": "nvidia", "model": "...", "input_nanos_per_million": 200000000, "output_nanos_per_million": 800000000}` | Your price for a model that we do not know: here $0.20 and $0.80 for a million tokens |
| `POST /own-prices/{id}/remove` | | The model is refused again on a paid key |

- **Your cap is only as right as this price.** If it is too low, the provider's bill can pass the cap.
- If the provider has several prices for input, for example for long requests, enter the highest.
- If we learn a price for the model later, ours counts.

**For the operator:** the models of NVIDIA, which publishes no prices, are a list in `backend/gateway/providers.py`.
Compare it with [NVIDIA's own](https://integrate.api.nvidia.com/v1/models) from time to time. Also check the prices again. A new price is a new line in `prices.csv` with
the date from which it counts; never change a line. A line with empty prices ends a price. For OpenRouter,
`uv run python -m backend.migrations.openrouter_prices` adds the changed ones. Read them before you commit.

## Choose a backup

| Request | Body | What happens |
|---|---|---|
| `GET /fallbacks` | | Lists your backups |
| `POST /fallbacks` | `{"model": "openai/...", "backup": "groq/..."}` | If the first model's provider fails, the second gets the call. One backup for each model; a new one replaces the old |
| `POST /fallbacks/{id}/remove` | | No backup any more |

## Rate limits

| Request | Body | What happens |
|---|---|---|
| `GET /rate-limits` | | How close each model of the last 24 hours came to its limits |
| `POST /own-limits` | `{"model": "gemini/...", "calls_a_minute": 10, "tokens_a_minute": 250000, "calls_a_day": 20}` | Limits that you copied from the provider. At least one; leave out what has no limit. New ones replace the old |
| `POST /own-limits/{id}/remove` | | The model has no entered limits any more |

## The account

| Request | What happens |
|---|---|
| `GET /audit-log` | The newest 500 changes: when, what and which key, price or backup |
| `POST /account/delete` | Deletes the account with everything in it, at once and for good. Cancel your keys at the providers too, because backups of the database can still contain them |

There are limits: ten sign-ins in a minute from one address, and 500 changes a day. Cancelling and
removing always work. If a proxy stands in front of the control API, start `uvicorn` with
[`--forwarded-allow-ips`](https://uvicorn.dev/settings/#http) and the proxy's address. Otherwise
all people have the same address and share one limit.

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
| `make both halves with: python -m backend.shared.keys` | A half of the key pair is damaged, or the two were swapped. See [above](#run-the-backend) |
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
