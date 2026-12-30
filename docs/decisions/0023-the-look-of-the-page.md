# 23. The look of the page: a neutral console, where colour means something

- **Date:** 2026-12-30
- **Decided by:** Human (project owner) chose the direction, a console like Groq's, and approved the result. The agent chose the colours, fonts and details
- **Status:** Accepted; the look, the sign-in page and the new links are built and tested, also the pages Logs, Usage, Metrics and Rate limits. [Decision 24](0024-name-photo-and-theme.md) replaces "a plain icon" and "follows the system"

It replaces the look of [decision 22](0022-the-web-page.md). How the page is served and protected stays as decided there, with one addition: fonts.

## Question

The page grows: a list of calls, charts by the minute and rate limits are next. Six links in one row and
one long overview do not have room for them. How do we order the pages, and what should they look like?

## Options

| Question | Chosen | Not chosen |
|---|---|---|
| Order of pages | **Three links at the top, and the pages of each at the side** | One row of links: nine would not fit on a phone |
| Main colour | **Neutral greys, our green only for "ours" or "chosen"** | A coral accent as in the model: beside the red of an error it looks like one |
| Main button | **Nearly black** | Green: then green would mean two things |
| Fonts | **Inter and Space Grotesk, served by us** | From another website: it would learn who visits us, and the policy would need a hole |
| Account menu | **A plain icon** | Name and picture: we would have to store what we promise not to ask for |
| Light or dark | **Follows the system** | A switch: the page would have to store something in the browser |

## Decision

1. **Each colour is a named role** at the top of `frontend/src/styles.css`. Amber and red appear only when something needs attention, and always with a word or a number.
2. **The policy allows fonts from our own address,** and from no other (`font-src 'self'`). The fonts are packages with a pinned version, like all others. Their [licence](../../frontend/public/fonts-licence.txt) allows this and is served with them.
3. **One way to sign in, so one button.** It carries GitHub's own logo file, unchanged, in white or black, as [GitHub asks](https://brand.github.com/foundations/logo) (checked 2026-12-30).
4. **We took the order and the proportions from Groq's console, not its identity:** no logo, slogan, symbol or colour of it.
5. **In a chart, a model keeps its colour** on every view of a month. The first four have one each, all others together are grey. There is one scale for each chart, and the same numbers stand below it as a table.
6. **Metrics show how calls ended: good ones grey, refused ones blue, failed ones red.** We first took amber for the refused ones.
7. **A limit is drawn only beside bars of the same length of time.** Groq counts requests for a day and tokens for a minute, so only its token limit fits, and only to the bars of one minute. The page Rate limits shows all others.
8. **What is used of a limit is the provider's number, never ours.** After six recorded calls, Groq said that five of 100 were used: its count goes back during the day.

## Evidence

- **Contrast, calculated:** each tested pair of text and ground has at least 5.3 to 1, where [WCAG](https://www.w3.org/TR/WCAG22/#contrast-minimum) asks for 4.5. Borders of fields have at least 3.4 to 1, where it asks for 3.
- **In a real browser:** the automatic check (axe) finds no problem on the sign-in page and all others, in light, dark and at 320 pixels.
- **A mistake found on the way:** with a stored backup, the page was wider than a phone. The test had no backup, so it could not see that. Now it has one.
- **Chart colours, calculated** with a checker for colour-blind readers: neighbours in a bar differ enough, in light and dark. Our first grey for "Other" was too close to pink, so it changed. Amber and red beside each other look almost the same to some readers (a distance of 0.7, where 8 is the target), so refused calls are blue.

## What it costs us

- About 270 kB of font files in the build. A browser loads only the parts whose letters it needs, usually about 70 kB.
- A page is now two presses away if it belongs to another link at the top.
- GitHub's logo rules can change, and we have to notice.

## What would change our mind

People who do not find a page. Nobody outside the project has tried it yet.
