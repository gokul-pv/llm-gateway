# Decisions

One short record for each big decision: the question, the options, the evidence and
the cost. Each says who decided, a person or an agent. This kind of record is often
called an ADR (architecture decision record).

| # | Decision | Decided by | Status |
|---|---|---|---|
| [1](0001-two-services.md) | Split login and forwarding into two services | Agent (Claude) | Accepted |
| [2](0002-python-backend.md) | Python with FastAPI and Starlette | Human (project owner) chose Python; the agent chose the libraries | Accepted |
| [3](0003-direct-http-calls.md) | Call providers directly over HTTP | Agent (Claude) | Accepted |
| [4](0004-postgres-before-redis.md) | Keep budgets in Postgres and leave Redis out at first | Agent (Claude) | Accepted; the cap is proven on Postgres, and the speed is enough up to about 200 calls per second on one key |
| [5](0005-openai-format-only.md) | Apps always use OpenAI's format | Human (project owner); the agent interpreted the details | Accepted |
| [6](0006-refuse-when-unsure.md) | Refuse a call when the cap cannot be checked | Agent (Claude) | Accepted |
| [7](0007-envelope-encryption.md) | Encrypt each provider key with its own data key | Agent (Claude) | Replaced by [26](0026-kms-opens-the-key-once.md) before it was built |
| [8](0008-github-login.md) | Sign in with GitHub, without access to code | Human (project owner) chose GitHub; the agent chose the details | Accepted; built, tested with a pretend GitHub; the real one works |
| [9](0009-react-frontend.md) | React, TypeScript and Vite for the web page | Agent (Claude) | Accepted, not built |
| [10](0010-kubernetes-on-aws.md) | Kubernetes with Helm; AWS set up with Terraform | Human (project owner) asked for AWS and Kubernetes; the agent chose the tools | Accepted; the chart is built, the files for AWS are written |
| [11](0011-failover.md) | Switch to another provider only when the user allowed it | Human (project owner) asked for failover; the agent chose the rules | Accepted; built and tested |
| [12](0012-key-pair.md) | Lock provider keys with a key pair until there is a cloud key service | Agent (Claude) | Accepted; built and tested |
| [13](0013-login-details.md) | Login details: one day, a short public list, the attempt in a cookie | Agent (Claude) | Accepted; built, tested with a pretend GitHub; the real one works |
| [14](0014-gateway-keys-and-audit-log.md) | Gateway keys, and an audit log that the programs cannot change | Agent (Claude) | Accepted; built and tested |
| [15](0015-gemini-translation.md) | Gemini's thought signature travels with the tool call | Agent (Claude) | Accepted; built, tested with recorded answers |
| [16](0016-provider-keys-keep-their-budget.md) | A removed provider key keeps its row, its cap and its costs | Agent (Claude) | Accepted; built and tested |
| [17](0017-one-row-per-call.md) | The reservation and the record of a call are one row | Agent (Claude) | Accepted; built and tested |
| [18](0018-providers-in-the-first-release.md) | Which providers are in the first release | Human (project owner); the agent advised | Accepted; built, four without a real answer yet |
| [19](0019-prices-months-and-refusals.md) | How the cost of a call is counted: prices, months, refused and lost calls | Agent (Claude); the owner chose the month and that any model can be used | Accepted; built and tested, no real bill compared yet |
| [20](0020-how-failover-works.md) | Failover in detail: one backup, early stream errors, two records | Agent (Claude) | Accepted; built and tested |
| [21](0021-accounts.md) | Accounts: deletion, limits, and Postgres as a second barrier | Agent (Claude) | Accepted; built and tested |
| [22](0022-the-web-page.md) | The web page: served by the control API, with a strict policy | Agent (Claude); the owner chose the calm style | Accepted; built and tested in a real browser, pretend services |
| [23](0023-the-look-of-the-page.md) | The look of the page: a neutral console, where colour means something | Human (project owner) chose the direction; the agent chose the details | Accepted; built and tested |
| [24](0024-name-photo-and-theme.md) | Show who is signed in, and let people choose light or dark | Human (project owner); the agent chose the details | Accepted; built and tested with a pretend GitHub; the real one works |
| [25](0025-telemetry.md) | Numbers and traces that say nothing about a customer | Agent (Claude) | Accepted; built and tested |
| [26](0026-kms-opens-the-key-once.md) | AWS KMS opens the decryption key once, when the gateway starts | Human (project owner) chose the way; the agent chose the details | Accepted; built and tested with a pretend KMS |
| [27](0027-how-a-new-version-goes-out.md) | How a new version goes out, and what may run | Human (project owner) chose the tools and the steps; the agent chose the details | Accepted; built, tested on the test cluster |

## Add one

Copy the headings of an existing record and use the next number. Do not rewrite an old
decision. Write a new one, and mark the old one "Replaced by ...". Say plainly when a
decision rests on reasoning and not on a test.
