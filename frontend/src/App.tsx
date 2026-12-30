import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { type Me, onSignedOut, send, useLoad } from "./api";
import { Account } from "./pages/Account";
import { Apps } from "./pages/Apps";
import { Backups } from "./pages/Backups";
import { Logs } from "./pages/Logs";
import { Metrics } from "./pages/Metrics";
import { Models } from "./pages/Models";
import { ProviderKeys } from "./pages/ProviderKeys";
import { RateLimits } from "./pages/RateLimits";
import { SignIn } from "./pages/SignIn";
import { Usage } from "./pages/Usage";
import { Notice, Show, useChange } from "./parts";

const PAGES = {
  usage: { title: "Usage", show: Usage },
  metrics: { title: "Metrics", show: Metrics },
  "rate-limits": { title: "Rate limits", show: RateLimits },
  logs: { title: "Logs", show: Logs },
  apps: { title: "Apps", show: Apps },
  "provider-keys": { title: "Provider keys", show: ProviderKeys },
  models: { title: "Prices", show: Models },
  backups: { title: "Backups", show: Backups },
  account: { title: "Account", show: Account },
};
type Name = keyof typeof PAGES;

/** The links at the top. Each opens its first page; the others are at the side. */
const PARTS: { title: string; pages: Name[] }[] = [
  { title: "Dashboard", pages: ["usage", "metrics", "rate-limits", "logs"] },
  { title: "Keys", pages: ["apps", "provider-keys"] },
  { title: "Models", pages: ["models", "backups"] },
];

function hashChanges(listener: () => void) {
  addEventListener("hashchange", listener);
  return () => removeEventListener("hashchange", listener);
}

/** The part after "#/" says which page is open, so back, forward and bookmarks work. */
function usePage(): Name {
  const name = useSyncExternalStore(hashChanges, () => location.hash.slice(2));
  return Object.hasOwn(PAGES, name) ? (name as Name) : "usage"; // also for "overview", its old name
}

export function App() {
  const me = useLoad<Me>("/me");
  const [signedOut, setSignedOut] = useState(false);
  useEffect(() => onSignedOut(() => setSignedOut(true)), []);
  if (signedOut) return <SignIn />;
  return <Show from={me}>{(data) => <SignedIn me={data} />}</Show>;
}

function SignedIn({ me }: { me: Me }) {
  const name = usePage();
  const { title, show: Page } = PAGES[name];
  const part = PARTS.find((each) => each.pages.includes(name));
  const heading = useRef<HTMLHeadingElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const opened = useRef(name);
  const { busy, problem, run } = useChange();
  useEffect(() => {
    document.title = `${title} · LLM gateway`;
    if (opened.current !== name) heading.current?.focus(); // so a screen reader says it
    opened.current = name;
  }, [name, title]);

  return (
    <div className="frame">
      <a
        className="skip"
        href="#main"
        onClick={(event) => {
          event.preventDefault(); // our own addresses begin with "#"
          heading.current?.focus();
        }}
      >
        Skip to the content
      </a>
      <header className="top">
        <a className="brand" href="#/usage">
          <img src="/favicon.svg" alt="" width="26" height="26" />
          LLM gateway
        </a>
        <nav aria-label="Main">
          {PARTS.map((each) => (
            <a key={each.title} href={`#/${each.pages[0]}`} aria-current={each === part ? "true" : undefined}>
              {each.title}
            </a>
          ))}
        </nav>
        <button type="button" className="round" popoverTarget="menu" aria-label="Your account">
          <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" aria-hidden="true">
            <path strokeWidth="1.75" strokeLinecap="round" d="M5 20a7 7 0 0 1 14 0M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8" />
          </svg>
        </button>
        <div id="menu" className="menu" popover="auto" ref={menu}>
          <a href="#/account" onClick={() => menu.current?.hidePopover()}>
            Account
          </a>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              menu.current?.hidePopover();
              void run(async () => {
                await send("/logout");
                location.assign("/");
              });
            }}
          >
            Sign out
          </button>
        </div>
      </header>
      <nav className="side" aria-label={part?.title ?? "Account"}>
        {(part?.pages ?? (["account"] as const)).map((each) => (
          <a key={each} href={`#/${each}`} aria-current={each === name ? "page" : undefined}>
            {PAGES[each].title}
          </a>
        ))}
      </nav>
      <main id="main">
        {problem && <Notice kind="bad">{problem}</Notice>}
        <h1 ref={heading} tabIndex={-1}>
          {title}
        </h1>
        <Page key={name} me={me} />
      </main>
    </div>
  );
}
