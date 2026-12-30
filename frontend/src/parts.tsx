/** The few parts that every page is made of. */

import { type ReactNode, useId, useState } from "react";
import { type Loaded, type Me, words } from "./api";
import { dollars, exactDollars } from "./money";

export function Money({ nanos }: { nanos: number }) {
  return <span title={exactDollars(nanos)}>{dollars(nanos)}</span>;
}

/** The model of a call. Without a name, the call was refused before we knew the model. */
export function Called(props: { me: Me; provider: string | null; model: string | null }) {
  const { me, provider, model } = props;
  if (model) return <code>{`${provider}/${model}`}</code>;
  if (!provider) return "Unknown provider";
  return `${me.providers.find((each) => each.id === provider)?.name ?? provider}, model not known`;
}

export const fullness = (used: number, most: number) =>
  used >= most ? "full" : used >= most * 0.8 ? "near" : "room";

/** The used part of a limit. The numbers stand beside it as text. */
export function Meter(props: { label: string; most: number; used: number; held?: number }) {
  const { label, most, used, held = 0 } = props;
  const share = (part: number) => Math.min(100, (part / most) * 100);
  return (
    <div
      className={`meter ${fullness(used + held, most)}`}
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(share(used + held))}
    >
      <span style={{ width: `${share(used)}%` }} />
      <span className="held" style={{ width: `${Math.min(share(held), 100 - share(used))}%` }} />
    </div>
  );
}

export function Notice({ kind, children }: { kind: "info" | "warn" | "bad"; children: ReactNode }) {
  return (
    <div className={`notice ${kind}`} role={kind === "bad" ? "alert" : undefined}>
      {children}
    </div>
  );
}

/** Shows what was loaded, or why not. */
export function Show<T>({ from, children }: { from: Loaded<T>; children: (data: T) => ReactNode }) {
  if (from.data !== undefined) return children(from.data);
  if (from.problem) {
    return (
      <Notice kind="bad">
        {from.problem}{" "}
        <button type="button" className="link" onClick={() => void from.reload()}>
          Try again
        </button>
      </Notice>
    );
  }
  return (
    <div className="loading" role="status">
      <span className="hidden">Loading</span>
    </div>
  );
}

export function Field(props: {
  label: string;
  help?: ReactNode;
  problem?: string | undefined;
  children: (about: { id: string; "aria-describedby": string; "aria-invalid": boolean }) => ReactNode;
}) {
  const id = useId();
  const about = `${id}-about`;
  return (
    <div className="field">
      <label htmlFor={id}>{props.label}</label>
      {props.children({ id, "aria-describedby": about, "aria-invalid": !!props.problem })}
      <div id={about}>
        {props.problem && <p className="problem">{props.problem}</p>}
        {props.help && <p className="help">{props.help}</p>}
      </div>
    </div>
  );
}

/** Runs one change at a time, and keeps what went wrong. */
export function useChange() {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  async function run(change: () => Promise<unknown>) {
    setBusy(true);
    setProblem(undefined);
    try {
      await change();
    } catch (found) {
      setProblem(words(found));
    } finally {
      setBusy(false);
    }
  }
  return { busy, problem, run };
}

/** A change that cannot be taken back: the first press only asks. */
export function Ask(props: {
  label: string;
  about: string; // what it is for, because "Cancel" alone says nothing to a screen reader
  question: string;
  yes: string;
  change: () => Promise<unknown>;
}) {
  const [open, setOpen] = useState(false);
  const { busy, problem, run } = useChange();
  if (!open) {
    return (
      <button type="button" className="quiet" onClick={() => setOpen(true)}>
        {props.label} <span className="hidden">{props.about}</span>
      </button>
    );
  }
  return (
    <div className="ask" role="group" aria-label={props.question}>
      <p>{props.question}</p>
      {problem && <Notice kind="bad">{problem}</Notice>}
      <div className="row">
        <button type="button" className="danger" disabled={busy} onClick={() => void run(props.change)}>
          {props.yes}
        </button>
        <button type="button" autoFocus onClick={() => setOpen(false)}>
          Keep it
        </button>
      </div>
    </div>
  );
}

export function Copy({ text, label }: { text: string; label: string }) {
  const [said, setSaid] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setSaid("Copied");
    } catch {
      setSaid("Select the text and copy it yourself");
    }
    setTimeout(() => setSaid(""), 3000);
  }
  return (
    <>
      <button type="button" className="small" onClick={() => void copy()} aria-label={label}>
        {said || "Copy"}
      </button>
      <span className="hidden" role="status">
        {said}
      </span>
    </>
  );
}

/** Wide tables scroll inside their own box, which the keyboard can reach. */
export function Table({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="table" role="region" aria-label={label} tabIndex={0}>
      <table>{children}</table>
    </div>
  );
}

const DAY = new Intl.DateTimeFormat("en", { day: "numeric", month: "short", timeZone: "UTC" });
const PRECISE = { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" } as const;
const TIME = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });
export const day = (iso: string) => DAY.format(new Date(iso));
export const time = (iso: string) => TIME.format(new Date(iso));
/** To the second. The year only if it is not this one. */
export function precise(iso: string): string {
  const at = new Date(iso);
  const old = at.getFullYear() !== new Date().getFullYear();
  return at.toLocaleString("en", old ? { ...PRECISE, year: "numeric" } : PRECISE);
}
const SHORT = new Intl.NumberFormat("en", { notation: "compact" });
export const compact = (value: number) => SHORT.format(value);
export const count = (value: number) => value.toLocaleString("en");
export const plural = (value: number, one: string, many = `${one}s`) =>
  `${count(value)} ${value === 1 ? one : many}`;

export const delay = (ms: number | null) =>
  ms === null ? "–" : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;

const MEANING: Record<number, string> = {
  400: "The request had a mistake.",
  402: "The cap was reached, or the account at the provider has no credit left.",
  404: "The model or its provider key was not found.",
  408: "The app sent its request too slowly.",
  409: "The provider key was changed at that moment.",
  413: "The request was too large.",
  415: "The app did not send JSON.",
  424: "The provider did not accept your stored key.",
  429: "Too many calls at once, here or at the provider.",
  499: "The app left before the answer was complete.",
  500: "A mistake inside the gateway.",
  502: "The provider failed or gave no proper answer.",
  503: "The provider, or the gateway's database, was not available.",
  504: "The provider did not answer in time.",
};

/** Why a call did not go well. */
export function meaning(status: number | null): string {
  if (status === null) return "The gateway stopped in the middle of the call. It is charged in full.";
  return MEANING[status] ?? "The provider refused the call.";
}
