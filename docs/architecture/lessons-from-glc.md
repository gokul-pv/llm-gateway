# What we learned from glc

glc (version 5) is a gateway written for a course, released under the MIT licence. We
read its source code, not only its README, before designing ours. It has goals that
ours does not, such as voice, chat channels and teaching. The points below are
about our goals.

"Reproduced" means a test shows it. "Read" means we found it in the code only.

## What to avoid

| Finding | Where | Evidence | What we do |
|---|---|---|---|
| Streamed calls are recorded with zero tokens, so they look free | `glc/routes/chat.py:804-818` | **Reproduced:** billed 3 times the cap | Ask for token counts in every stream; unknown means full charge |
| The budget check reads past spending but reserves nothing | `glc/economics/budget.py:429` | **Reproduced:** 50 calls at once billed 5 times the cap | Reserve before the call |
| A new connection for every call | `glc/providers.py:473, 611, 854` | Measured in our own copy of this pattern: about 1 ms more at the median, without encryption | One shared client |
| The Gemini key is part of the web address | `glc/providers.py:853` | Read | Send it in the `x-goog-api-key` header |
| `/v1/chat` has no login check | `glc/routes/chat.py:553` | Read | Login by default |
| The caller says who pays | `glc/routes/chat.py:563` | Read | The key decides |
| Rate limits are fixed in the code | `glc/routing/core.py:10` | Read | Read them from the provider |
| The ledger is written with blocking calls | `glc/db.py` | Read | An async database driver |

**How the test was set up.** glc sends one call at a time correctly: the cap held, so
the setup is fair to it. For all glc tests we raised its built-in limits on calls and
tokens per minute, including a two-second pause between calls to one provider. With
those limits in place, the calls would not all start together. They protect against
speed, not against cost.

## What to reuse as ideas

| Idea | Where |
|---|---|
| Work out the worst cost *before* a call, and refuse instead of quietly changing it | `glc/economics/budget.py` |
| Prices in a file, not in code | `glc/economics/pricing.yaml` |
| Rules for trying another provider | `glc/routing/` |
| A guard against internal addresses | `glc/security/ssrf.py` |
| Field names for measurements | `glc/telemetry/` |

We copied no code.
