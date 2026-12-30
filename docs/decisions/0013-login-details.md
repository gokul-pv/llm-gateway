# 13. Login details: one day, a short public list, the attempt in a cookie

- **Date:** 2026-12-28
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted. Built and tested with a pretend GitHub; the first real sign-in worked on 2026-12-30

## Question

[Decision 8](0008-github-login.md) chose GitHub login with sessions on the server. How long does a
session last, how does a route become public, and where do we keep a login that has only started?

A started login has two random values. `state` proves that GitHub's answer belongs to this browser.
The *verifier* is the secret of PKCE: GitHub gives out a token only to whoever knows it, so a stolen
code is useless ([RFC 7636](https://www.rfc-editor.org/rfc/rfc7636)).

## Options

| Question | Chosen | Not chosen |
|---|---|---|
| Length of a session | **One day**, never made longer. Signing in again is a few clicks | Weeks: a stolen cookie works for longer |
| Which routes need a login | **All**, checked in front of the routes. Public ones are on a list of three | A check in each route: one can be forgotten |
| Where a started login is kept | **In the browser's cookie**, for 10 minutes | A table: anyone without an account could fill it |
| Change sent from another website | **Refused** unless the browser's `Origin` header is exactly our address. No header: refused | Only a `SameSite` cookie: one barrier instead of two |
| GitHub's token | **Dropped** after one question: who is this? | Stored: one more secret to lose |

## Decision and evidence

The rules follow [RFC 9700](https://www.rfc-editor.org/rfc/rfc9700.html), the current security advice
for this kind of login, and [GitHub's documentation](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps).
We removed each protection in turn, and a test failed each time. The address people land on after
login is fixed, so a link cannot send them elsewhere.

Over HTTPS the cookie names start with `__Host-`. A browser accepts such a cookie only from our exact
address, not from another subdomain ([MDN](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie#cookie_prefixes)).
We read these cookies ourselves, because the framework's reader removes some odd bytes around a name.
With it, another subdomain could plant a cookie that the browser accepts and we take for ours
([this kind of attack](https://portswigger.net/research/cookie-chaos-how-to-bypass-host-and-secure-cookie-prefixes)).

A user has one workspace, and `users.workspace_id` points to it. Two first logins at the same moment
wait for each other, so they cannot make two.

*Outside facts checked on 2026-12-28.*

## What it costs us

- People sign in once a day.
- Every request to the control API reads the session from the database. Only people use it, so this is fine.
- Dropping GitHub's token does not cancel it at GitHub. It can read public facts only; since [decision 24](0024-name-photo-and-theme.md), email addresses too.
- Two logins started in two tabs of one browser: only the last one works. The other gets a clear message.
- The server's own access log is off, because it would contain GitHub's code. A proxy in front of us
  must not log the part of an address after `?` either.

## What would change our mind

Users who complain about signing in every day, or teams, where a workspace has more than one user.
