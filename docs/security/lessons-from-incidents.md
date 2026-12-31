# Lessons from real incidents

LiteLLM is a widely used open-source LLM gateway. It does the same job as ours
and holds the same kind of keys, so its published incidents show what is likely
to go wrong here. This page is about learning from them. LiteLLM published
these details openly, and that is what makes the lessons possible.

All sources were checked on 2026-12-28.

**Where our fixes stand today.** Cases 1 to 5 have a small demo in
[`experiments/security`](../../experiments/security): a vulnerable version, a
fixed version and one check that fails on the first and passes on the second.
**The demos are not the product.** The product fixes are planned, and each case
names the task that builds them. For cases 6 and 7, the repository settings exist
as files, but they have not yet run on GitHub.

| # | Incident | Demo | In the product |
|---|---|---|---|
| 1 | SQL injection at login | Tested | Planned, M1 |
| 2 | Safety check bypassed | Tested | Planned, M1 |
| 3 | Fake spending | Tested | Planned, M3 |
| 4 | Caller picks the address | Tested | Planned, M2 and M6 |
| 5 | Endpoint open by mistake | Tested | Planned, M1 |
| 6 | Poisoned packages, March 2026 | - | Files ready, not yet run on GitHub |
| 7 | Poisoned release, October 2026 | - | Files ready, not yet run on GitHub |

Run the demos with `uv run pytest experiments/security`.

---

## 1. SQL injection at login

[CVE-2026-42208](https://github.com/BerriAI/litellm/security/advisories/GHSA-r75f-5x8p-qvmc),
versions 1.81.16 up to (not including) 1.83.7.

**What happened.** Anyone who could reach the gateway could read its database,
including stored provider keys. No login was needed. The security company Sysdig
saw targeted attempts
[about 36 hours after publication](https://www.sysdig.com/blog/cve-2026-42208-targeted-sql-injection-against-litellms-authentication-path-discovered-36-hours-following-vulnerability-disclosure).

**Cause.** The caller's key was pasted into the text of a database query. A
specially written "key" could therefore change what the query did. This is
called SQL injection.

**How to fix it.** Send the value separately from the query. The database then
treats it only as a value, whatever it contains.

**How LiteLLM fixed it** ([code change](https://github.com/BerriAI/litellm/commit/1214dc93b372dda6a68e46d869f9472287562799)):

```python
WHERE v.token = '{token}'   # before
WHERE v.token = $1          # after; the hashed token is passed separately
```

An automated review on [the pull request](https://github.com/BerriAI/litellm/pull/25467)
pointed out that it added no test.

**How we fix it** ([`fixed.py`](../../experiments/security/case_1_sql_injection/fixed.py)):

```python
db.execute("SELECT name FROM accounts WHERE token_hash = ?", (token_hash,))
```

- A lint rule (`S608`) rejects queries built from text. It is on now.
- The database stores only a hash of each gateway key. *Planned.*
- Provider keys are encrypted with a key that is not in the database, so a stolen
  database alone does not reveal them. *Planned.*
- Fixes for this kind of problem ship within 24 hours, because attackers needed
  only 36. *Planned; a target, not a record.*

---

## 2. Safety check bypassed

[GHSA-6g5v-v6mm-qqfv](https://github.com/BerriAI/litellm/security/advisories/GHSA-6g5v-v6mm-qqfv)

**What happened.** Any user with a valid key could get past the safety checks and
obtain the provider key and the admin key.

**Cause.** The request was read twice, in two ways. If the content type was
written with mixed upper and lower case, the check saw an empty request, while
the code that did the work saw the full one.

**How to fix it.** Read the request once and give every later step the same result.

**How LiteLLM fixed it.** Both steps now read the content type in the same way.

**How we fix it** ([`fixed.py`](../../experiments/security/case_2_request_read_twice/fixed.py)):

```python
class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
```

The request is read once into one strict object, and only that object is passed
on. Content types other than JSON are refused.

*A cost of this choice:* OpenAI adds new fields over time. The product must have a
list of known fields and return a clear error for the rest, not drop them silently.

---

## 3. Fake spending

[GHSA-9wxp-g93x-vmcv](https://github.com/BerriAI/litellm/security/advisories/GHSA-9wxp-g93x-vmcv)

**What happened.** A caller without a key could add any amount to the recorded
spending, which could use up a budget and block its real users.

**Cause.** A cost was taken from the request, even when login had failed.

**How to fix it.** Never let the caller state a cost or an identity.

**How LiteLLM fixed it.** Costs sent by the caller are ignored.

**How we fix it** ([`fixed.py`](../../experiments/security/case_3_fake_spending/fixed.py)):
the account comes from the key, the cost from the provider's token counts and our
price list, and a refused call changes nothing.

```python
account = self.keys.get(key)
if account is None:
    return 401
```

---

## 4. Caller picks the address

[GHSA-xxg4-3v2c-w2vc](https://github.com/BerriAI/litellm/security/advisories/GHSA-xxg4-3v2c-w2vc)

**What happened.** A caller could make the gateway send requests to an address of
their choice, including internal ones. This is called server-side request forgery
(SSRF). On a cloud machine, one internal address hands out the machine's own
credentials.

**Cause.** A key sent in the request could be a piece of JSON, and that JSON could
contain web addresses.

**How to fix it.** Do not take addresses from callers. Limit outgoing traffic as well.

**How LiteLLM fixed it.** Keys of that shape are rejected by default.

**How we fix it** ([`fixed.py`](../../experiments/security/case_4_caller_picks_address/fixed.py)):

```python
if not KEY_SHAPE.fullmatch(key):
    raise ValueError("this does not look like a provider key")
return ADDRESSES[provider], key  # our own fixed list
```

In Kubernetes, a network rule also limits outgoing traffic. *Tested on a test cluster.*

---

## 5. Endpoint open by mistake

[GHSA-f67f-9557-458c](https://github.com/BerriAI/litellm/security/advisories/GHSA-f67f-9557-458c)

**What happened.** An endpoint looked protected but needed no login.

**Cause.** The setting was written as the text `"true"`. One place accepted that as
"yes", and another accepted only the real value `true`.

**How to fix it.** Read a setting in one place, and choose the safe side when in doubt.

**How LiteLLM fixed it.** Both places now read the setting in the same way.

**How we fix it** ([`fixed.py`](../../experiments/security/case_5_open_endpoint/fixed.py)):
login is needed unless a route is marked public, and a wrong setting stops startup.

```python
public: bool = False  # strict: the text "true" is an error
```

---

## 6. Poisoned packages, March 2026

[GHSA-5mg7-485q-xm76](https://github.com/advisories/GHSA-5mg7-485q-xm76)

**What happened.** On 24 March 2026, versions 1.82.7 and 1.82.8 on PyPI contained
code that stole credentials. One of its tricks was a `.pth` file. Python runs
these at startup, so nobody had to import the package.

**Cause.** A publishing token leaked through Trivy, a security scanner used in the
project's automated builds, which had itself been compromised.

**How to fix it.** Accept only the exact files you chose earlier, wait before taking
new releases, and keep long-lived secrets out of the build.

**How LiteLLM fixed it.** PyPI quarantined the project while the bad versions were removed.

**How we fix it:**

```toml
exclude-newer = "7 days"                 # pyproject.toml: skip brand-new releases
```

```yaml
uses: actions/checkout@3d3c42e5aac5...   # ci.yml: an exact commit, not a tag
```

- `uv.lock` stores a hash of every package, and CI installs with `--locked`.
- CI can only read the repository, and it holds no publishing token.
- We do not depend on LiteLLM. See [decision 3](../decisions/0003-direct-http-calls.md).

*What this does not cover:* a bad release that nobody notices for more than seven
days. An urgent security fix also needs a deliberate exception to the waiting time.

---

## 7. Poisoned release, October 2026

[LiteLLM's final report](https://docs.litellm.ai/blog/security-incident-oct-21-2026-attack-chain)

**What happened.** On 21 October 2026, version 1.107.0 was published with malicious code.

**Cause.** A chain of small mistakes:

1. In May, an admin key was committed to a public repository.
2. It was deleted about three hours later but **never cancelled**.
3. Months later it still worked. It led to a personal GitHub token with wide access.
4. That token could read secrets through the build system and override branch protection.

**How to fix it.** Cancel a leaked key first. Give tokens the smallest possible
access. Allow nobody to skip the branch rules.

**How LiteLLM fixed it.** They removed the release, locked publishing and set out to
replace every token. We have not found the list of process changes they promised.

**How we fix it:**

- A secret scan (`gitleaks`) runs before each commit and over the whole history in CI.
- [SECURITY.md](../../SECURITY.md) puts "cancel the key" first and "clean the history" fifth.
- No personal tokens in CI. When we publish, we will use short-lived identities. *Planned, M6.*
- Branch protection without exceptions. *Planned; needs the GitHub repository.*

---

## What the seven cases have in common

1. **Trusting the caller** (1 to 4). The gateway believed a value it should have worked out itself.
2. **Two readings of one thing** (2 and 5). Two parts of the code disagreed about the same input.
3. **Trusting the build** (6 and 7). The attack came through tools and tokens, not through the product.

These are the starting points of [our threat model](threat-model.md).
