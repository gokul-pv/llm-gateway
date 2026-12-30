# 22. The web page: served by the control API, with a strict policy

- **Date:** 2026-12-29
- **Decided by:** Agent (Claude), open to challenge by the owner. The owner chose the calm style and that users can name any model
- **Status:** Accepted; built and tested in a real browser, with a pretend GitHub and pretend providers. [Decision 23](0023-the-look-of-the-page.md) replaces the look, not the protection

[Decision 9](0009-react-frontend.md) chose React and Vite. This one is about how the page is served and protected.

## Question

People type provider keys into this page. How do we keep a planted script from taking them?

## Options

| Option | Good | Bad |
|---|---|---|
| **The control API serves the built files** | One address, so the cookie and the `Origin` check stay as strict as they are; no other server to protect | Python sends the files, which is slower than a file server |
| A file server or a CDN | Fast | A second address, or a proxy, and its settings become part of the security |

## Decision

1. **The control API reads the built files once, when it starts.** It answers only these exact addresses, so an address can never lead to another file.
2. **A content security policy allows only our own files** ([the standard](https://www.w3.org/TR/CSP3/), checked 2026-12-29). No script inside the page, no other website, no frame. *Trusted types* also stop text from becoming HTML by mistake.
3. **Few packages.** Only React runs in the page. Money, charts and page changes are our own small code. Each package is pinned, waits 7 days and runs no install script.
4. **The key is shown nowhere.** Its field is emptied after sending, and the page stores nothing in the browser.
5. **Consent names the company.** Before somebody chooses a backup, the page says who will get the whole text. The name comes from the same list that the gateway uses for its calls.
6. **All numbers come from one statement in the database,** so they are of the same moment and add up.

## Evidence

[`test_browser.py`](../../backend/tests/test_browser.py) does the whole path in Chromium: sign in, add a key, make an app key, call, enter a price, choose a backup, reach a cap, cancel, delete the account. A planted script does not run and cannot send anything. An automatic check (axe) finds no accessibility problem on six pages, in light, dark and at 320 pixels. The dashboard shows the same cost as a direct database query, to the last nano-dollar.

## What it costs us

- After a new build, the control API must start again.
- The dashboard reads every call of its period. A million calls take about 2 seconds on a laptop, and after 15 seconds the page shows an error. A table with daily sums would be faster, but nobody needs it yet.
- An automatic check finds only a part of all accessibility problems. Nobody has used the page with a screen reader yet.
- Trusted types work only in browsers that know them. The rest of the policy works in all current ones.
- Google does not send its rate limits with an answer. People copy them from AI Studio into the page, and a copied number gets old without a warning.

## What would change our mind

A customer with several million calls in a month: then we need the table with daily sums.

Many people open the page at once, so that sending files slows down the API. Then a CDN with the same policy.
