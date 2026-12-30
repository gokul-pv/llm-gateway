import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { type Me, onSignedOut, send, useLoad } from "./api";
import { Account } from "./pages/Account";
import { Apps } from "./pages/Apps";
import { Backups } from "./pages/Backups";
import { Models } from "./pages/Models";
import { Overview } from "./pages/Overview";
import { ProviderKeys } from "./pages/ProviderKeys";
import { SignIn } from "./pages/SignIn";
import { Notice, Show, useChange } from "./parts";

const PAGES = {
  overview: { title: "Overview", show: Overview },
  "provider-keys": { title: "Provider keys", show: ProviderKeys },
  apps: { title: "Apps", show: Apps },
  models: { title: "Models", show: Models },
  backups: { title: "Backups", show: Backups },
  account: { title: "Account", show: Account },
};
type Name = keyof typeof PAGES;

function hashChanges(listener: () => void) {
  addEventListener("hashchange", listener);
  return () => removeEventListener("hashchange", listener);
}

/** The part after "#/" says which page is open, so back, forward and bookmarks work. */
function usePage(): Name {
  const name = useSyncExternalStore(hashChanges, () => location.hash.slice(2));
  return Object.hasOwn(PAGES, name) ? (name as Name) : "overview";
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
  const heading = useRef<HTMLHeadingElement>(null);
  const opened = useRef(name);
  const { busy, problem, run } = useChange();
  useEffect(() => {
    document.title = `${title} · LLM gateway`;
    if (opened.current !== name) heading.current?.focus(); // so a screen reader says it
    opened.current = name;
  }, [name, title]);

  return (
    <>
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
        <a className="brand" href="#/overview">
          <img src="/favicon.svg" alt="" width="24" height="24" />
          LLM gateway
        </a>
        <nav aria-label="Pages">
          {Object.entries(PAGES).map(([each, page]) => (
            <a key={each} href={`#/${each}`} aria-current={each === name ? "page" : undefined}>
              {page.title}
            </a>
          ))}
        </nav>
        <button
          type="button"
          className="quiet"
          disabled={busy}
          onClick={() =>
            void run(async () => {
              await send("/logout");
              location.assign("/");
            })
          }
        >
          Sign out
        </button>
      </header>
      <main id="main">
        {problem && <Notice kind="bad">{problem}</Notice>}
        <h1 ref={heading} tabIndex={-1}>
          {title}
        </h1>
        <Page key={name} me={me} />
      </main>
    </>
  );
}
