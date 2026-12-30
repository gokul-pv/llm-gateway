# 24. Show who is signed in, and let people choose light or dark

- **Date:** 2026-12-30
- **Decided by:** Human (project owner) asked for name, username, photo, email and a switch. The agent chose the details
- **Status:** Accepted; built and tested with a pretend GitHub. The owner then signed in with the real one on 2026-12-30, and the page showed the profile

It replaces three parts of older decisions: "no scopes" in [decision 8](0008-github-login.md), and "a plain icon" and "follows the system" in [decision 23](0023-the-look-of-the-page.md).

## Question

After the first real sign-in, the page did not say whose account was open. A person with two GitHub accounts
could not tell. And the page followed the system's light or dark, with no way to change it. What do we ask GitHub for, what do we keep, and
where does the choice of a theme live?

## Options

| Question | Chosen | Not chosen |
|---|---|---|
| What we ask for | **The scope `user:email`,** which can only [read email addresses](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps) (checked 2026-12-30) | No scope: then GitHub tells only a public address, and most people have none. `user`: it could also change the profile |
| Which email | **The main one, if GitHub has verified it** | The public one: it can be another one |
| Where the profile lives | **In our database, new with every sign-in** | Asking GitHub each time: we would have to keep its token. In the browser: a script could read it |
| The photo | **The browser loads it from GitHub** | A copy: one more thing to store, check and delete |
| The theme | **One button; the system decides until somebody presses it** | A menu with three choices: "System" needs an explanation. Saved in the account: the sign-in page could not know it |

## Decision

1. **GitHub's number still says who somebody is.** Name, username and email are only shown. They can change, or move to another person.
2. **Without an email, the sign-in goes on.** People can refuse that part at GitHub, and the page then says that it is missing.
3. **The policy allows pictures from one more address,** `https://avatars.githubusercontent.com/u/`, and nothing else from there. GitHub is not told on which page the photo is shown.
4. **Everybody signs in once more after the update.** The database change ends all sessions, so nobody is signed in without a name.
5. **The chosen theme is one word in the browser's storage.** Going back to what the system uses removes it. A small file of ours sets the theme before the page is drawn, so the other one does not flash.

## Evidence

- **Sign-in works** with a verified email, an unverified one, a refused one and an answer that makes no sense. Only the first is shown.
- **A name with HTML in it** is plain text on the page.
- **Deleting the account** removes name, username and email. No email address appears in the log.
- **The programs' database user** may change these three columns and not GitHub's number, so it cannot give an account to somebody else.
- **In a real browser:** the theme stays after loading the page again, and on the page about a failed sign-in. The automatic check (axe) finds no problem with the menu open.

## What it costs us

- **We hold personal data now.** Whoever steals the database gets names and email addresses. Backups keep them until they expire.
- GitHub shows people one more permission before the first sign-in.
- We drop GitHub's token after the sign-in, but do not cancel it there. Until it ends, it could read email addresses, and not only public facts.
- GitHub can see that somebody opens our page, because the photo comes from there.
- A changed name appears only after the next sign-in.

## What would change our mind

People who do not want to give an email address. Nothing needs it, so we could stop asking.
