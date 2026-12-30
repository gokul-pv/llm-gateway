# 8. Sign in with GitHub, without access to code

- **Date:** 2026-12-28
- **Decided by:** Human (project owner) chose GitHub; the agent chose the details
- **Status:** Accepted; built and tested with a pretend GitHub. Details in [decision 13](0013-login-details.md). "No scopes" is replaced by [decision 24](0024-name-photo-and-theme.md)

## Question

How do people sign in?

## Options

| Option | Good | Bad |
|---|---|---|
| **GitHub login, no scopes, session on the server** | No passwords to protect; sessions can be ended at once | Needs a GitHub account |
| Session inside a signed token (JWT) | No database lookup | Cannot be cancelled easily |

## Decision and evidence

GitHub's login with `state` and PKCE. The browser gets a random session id in a cookie that scripts cannot read, and the database stores only its hash.

## What it costs us

If GitHub is down, nobody can sign in. Apps with a gateway key keep working.

## What would change our mind

The first enterprise customer needs company login.
