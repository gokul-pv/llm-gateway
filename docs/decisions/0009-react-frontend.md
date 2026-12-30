# 9. React, TypeScript and Vite for the web page

- **Date:** 2026-12-28
- **Decided by:** Agent (Claude), open to challenge by the owner
- **Status:** Accepted and built ([decision 22](0022-the-web-page.md) says how it is served and protected)

## Question

What do we build the web page with?

## Options

| Option | Good | Bad |
|---|---|---|
| **React with Vite, as plain files** | Widely known; no extra server to protect | Loads data after the page opens |
| Next.js | Server rendering | Another server that could see keys; not needed behind a login |
| HTML from Python | Fewest parts | Harder to build a live dashboard |

## Decision and evidence

React with Vite. Based on reasoning, not on an experiment. The page is behind a login, so search engines and first-load tricks do not matter.

## What it costs us

A second language and its packages, which need the same supply-chain care.

## What would change our mind

The page stays so small that HTML from Python would do.
