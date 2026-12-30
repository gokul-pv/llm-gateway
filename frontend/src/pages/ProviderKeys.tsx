import { type FormEvent, useState } from "react";
import { type Me, type ProviderKey, send, useLoad } from "../api";
import { exactDollars, readDollars } from "../money";
import { Ask, Field, Notice, Show, useChange } from "../parts";
import { Cap } from "./Cap";

const MOST = 10 ** 15; // a million dollars, the same as in the backend

export function ProviderKeys({ me }: { me: Me }) {
  const keys = useLoad<ProviderKey[]>("/provider-keys");
  return (
    <>
      <p className="lead">
        The key that a provider gave you. We store it encrypted, and nobody can read it here again.
      </p>
      <Show from={keys}>
        {(found) => {
          const stored = found.filter((key) => !key.removed);
          const missing = me.providers.filter((p) => !stored.some((key) => key.provider === p.id));
          const old = found.filter((key) => key.removed);
          return (
            <>
              {stored.length > 0 && (
                <ul className="cards">
                  {stored.map((key) => (
                    <li key={key.id}>
                      <OneKey me={me} keyInfo={key} reload={keys.reload} />
                    </li>
                  ))}
                </ul>
              )}
              {missing.length > 0 && (
                <Add key={missing.map((each) => each.id).join()} providers={missing} old={old} reload={keys.reload} />
              )}
            </>
          );
        }}
      </Show>
    </>
  );
}

function OneKey(props: { me: Me; keyInfo: ProviderKey; reload: () => Promise<void> }) {
  const { keyInfo: key, reload } = props;
  const [open, setOpen] = useState<"key" | "cap">();
  const name = props.me.providers.find((each) => each.id === key.provider)?.name ?? key.provider;
  async function done() {
    await reload();
    setOpen(undefined);
  }
  return (
    <article aria-label={name}>
      <div className="heading">
        <h2>{name}</h2>
        <code>…{key.last_four}</code>
      </div>
      <Cap keyInfo={key} />
      {key.notice && <Notice kind="warn">{key.notice}</Notice>}
      {open === "key" && <Replace id={key.id} name={name} done={done} close={() => setOpen(undefined)} />}
      {open === "cap" && <Change keyInfo={key} name={name} done={done} close={() => setOpen(undefined)} />}
      {!open && (
        <div className="row">
          <button type="button" onClick={() => setOpen("cap")}>
            Change cap <span className="hidden">of {name}</span>
          </button>
          <button type="button" onClick={() => setOpen("key")}>
            Replace key <span className="hidden">of {name}</span>
          </button>
          <Ask
            label="Remove"
            about={`the key of ${name}`}
            question={`Remove the ${name} key? Calls to ${name} are refused at once. What was spent this month stays. Cancel the key at ${name} too.`}
            yes="Remove the key"
            change={async () => {
              await send(`/provider-keys/${key.id}/remove`);
              await reload();
            }}
          />
        </div>
      )}
    </article>
  );
}

function KeyField(props: { label: string; value: string; onChange: (value: string) => void }) {
  return (
    <Field label={props.label}>
      {(about) => (
        <input
          {...about}
          type="password"
          autoComplete="off"
          spellCheck={false}
          required
          value={props.value}
          onChange={(event) => props.onChange(event.target.value)}
        />
      )}
    </Field>
  );
}

function Replace(props: { id: string; name: string; done: () => Promise<void>; close: () => void }) {
  const [key, setKey] = useState("");
  const { busy, problem, run } = useChange();
  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await send(`/provider-keys/${props.id}/replace`, { key: key.trim() });
      await props.done();
    });
  }
  return (
    <form onSubmit={submit} aria-label={`Replace the key of ${props.name}`}>
      <KeyField label="New key" value={key} onChange={setKey} />
      <p className="help">The cap and the costs stay the same.</p>
      {problem && <Notice kind="bad">{problem}</Notice>}
      <div className="row">
        <button className="primary" disabled={busy}>
          Replace key
        </button>
        <button type="button" onClick={props.close}>
          Close
        </button>
      </div>
    </form>
  );
}

/** Free or paid, and the cap. Undefined: not chosen yet, so nobody makes a key free by mistake. */
interface Payment {
  free: boolean | undefined;
  cap: string;
}

function toSend({ free, cap }: Payment): { free: boolean; cap_nanos?: number } | string {
  if (free === undefined) return "Choose whether the key is free or paid.";
  if (free) return { free };
  const nanos = readDollars(cap);
  if (!nanos || nanos > MOST) return "Enter an amount in dollars, such as 20 or 12.50.";
  return { free, cap_nanos: nanos };
}

function PaymentFields(props: {
  value: Payment;
  problem: string | undefined;
  onChange: (value: Payment) => void;
}) {
  const { value, onChange } = props;
  return (
    <>
      <fieldset className="options">
        <legend>Does the provider charge for this key?</legend>
        <label>
          <input
            type="radio"
            name="payment"
            required
            checked={value.free === false}
            onChange={() => onChange({ ...value, free: false })}
          />
          <span>Yes, it is a paid key. Stop at a cap.</span>
        </label>
        <label>
          <input
            type="radio"
            name="payment"
            required
            checked={value.free === true}
            onChange={() => onChange({ ...value, free: true })}
          />
          <span>No, it is a free key.</span>
        </label>
      </fieldset>
      {value.free === false && (
        <Field
          label="Cap for each month, in dollars"
          problem={props.problem}
          help="Calls that could go over it are refused. It starts again on the first day of each month, in UTC."
        >
          {(about) => (
            <input
              {...about}
              inputMode="decimal"
              autoComplete="off"
              placeholder="20.00"
              required
              value={value.cap}
              onChange={(event) => onChange({ ...value, cap: event.target.value })}
            />
          )}
        </Field>
      )}
      {value.free && (
        <Notice kind="warn">
          A free key has no cap. If the provider does charge for it, we cannot notice or stop it. When
          you are not sure, choose paid.
        </Notice>
      )}
    </>
  );
}

function Change(props: {
  keyInfo: ProviderKey;
  name: string;
  done: () => Promise<void>;
  close: () => void;
}) {
  const { keyInfo: key } = props;
  const [payment, setPayment] = useState<Payment>({
    free: key.free,
    cap: key.cap_nanos === null ? "" : exactDollars(key.cap_nanos).replace(/[$,]/g, ""),
  });
  const [wrong, setWrong] = useState<string>();
  const { busy, problem, run } = useChange();
  function submit(event: FormEvent) {
    event.preventDefault();
    const asked = toSend(payment);
    if (typeof asked === "string") return setWrong(asked);
    setWrong(undefined);
    void run(async () => {
      await send(`/provider-keys/${key.id}/cap`, asked);
      await props.done();
    });
  }
  return (
    <form onSubmit={submit} aria-label={`Change the cap of ${props.name}`}>
      <PaymentFields value={payment} problem={wrong} onChange={setPayment} />
      {problem && <Notice kind="bad">{problem}</Notice>}
      <div className="row">
        <button className="primary" disabled={busy}>
          Save
        </button>
        <button type="button" onClick={props.close}>
          Close
        </button>
      </div>
    </form>
  );
}

function Add(props: { providers: Me["providers"]; old: ProviderKey[]; reload: () => Promise<void> }) {
  const [provider, setProvider] = useState(props.providers[0]?.id ?? "");
  const [key, setKey] = useState("");
  const [payment, setPayment] = useState<Payment>({ free: undefined, cap: "" });
  const [wrong, setWrong] = useState<string>();
  const { busy, problem, run } = useChange();
  const before = props.old.find((each) => each.provider === provider);
  function submit(event: FormEvent) {
    event.preventDefault();
    const asked = toSend(payment);
    if (typeof asked === "string") return setWrong(asked);
    setWrong(undefined);
    void run(async () => {
      await send("/provider-keys", { provider, key: key.trim(), ...asked });
      setKey("");
      setPayment({ free: undefined, cap: "" });
      await props.reload();
    });
  }
  return (
    <section>
      <h2>Add a key</h2>
      <form onSubmit={submit} aria-label="Add a provider key">
        <Field label="Provider">
          {(about) => (
            <select {...about} value={provider} onChange={(event) => setProvider(event.target.value)}>
              {props.providers.map((each) => (
                <option key={each.id} value={each.id}>
                  {each.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <KeyField label="Key" value={key} onChange={setKey} />
        <PaymentFields value={payment} problem={wrong} onChange={setPayment} />
        {before && before.spent_nanos > 0 && (
          <Notice kind="info">
            This month, {exactDollars(before.spent_nanos)} was spent with an earlier key of this
            provider. It still counts.
          </Notice>
        )}
        {problem && <Notice kind="bad">{problem}</Notice>}
        <button className="primary" disabled={busy}>
          Add key
        </button>
      </form>
    </section>
  );
}
