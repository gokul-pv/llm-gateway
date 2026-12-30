import { type FormEvent, useRef, useState } from "react";
import { type Entry, type Me, send, useLoad } from "../api";
import { Field, Notice, Show, Table, time, useChange } from "../parts";
import { Profile } from "../Profile";

const ACTIONS: Record<string, string> = {
  gateway_key_created: "Made a key for the app",
  gateway_key_cancelled: "Cancelled the key of the app",
  provider_key_added: "Added a provider key",
  provider_key_replaced: "Replaced a provider key",
  provider_key_removed: "Removed a provider key",
  provider_key_cap_changed: "Changed the cap, or free and paid",
  own_price_set: "Entered a price",
  own_price_removed: "Removed a price",
  fallback_set: "Chose a backup",
  fallback_removed: "Removed a backup",
  own_limits_set: "Entered rate limits",
  own_limits_removed: "Removed rate limits",
};

export function Account({ me }: { me: Me }) {
  const log = useLoad<Entry[]>("/audit-log");
  return (
    <>
      <section>
        <h2>Your GitHub account</h2>
        <Profile me={me} />
        <p className="help">
          Changed something at GitHub? It appears here after your next sign-in.
          {!me.email && " GitHub did not tell us a verified email address."}
        </p>
      </section>
      <section>
        <h2>Changes</h2>
        <p>
          The newest 500 changes in your account. The gateway can add to this list, but not change it. If
          you find something that you did not do, cancel your keys at the providers first.
        </p>
        <Show from={log}>
          {(entries) =>
            entries.length ? (
              <Table label="Changes">
                <thead>
                  <tr>
                    <th>When</th>
                    <th>Change</th>
                    <th>Of</th>
                  </tr>
                </thead>
                <tbody>
                  {entries.map((entry, index) => (
                    <tr key={index}>
                      <td>{time(entry.at)}</td>
                      <td>{ACTIONS[entry.action] ?? entry.action}</td>
                      <td>
                        {me.providers.find((each) => each.id === entry.subject)?.name ?? entry.subject}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : (
              <p className="empty">Nothing was changed yet.</p>
            )
          }
        </Show>
      </section>
      <Delete />
    </>
  );
}

const WORD = "delete";

function Delete() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [typed, setTyped] = useState("");
  const { busy, problem, run } = useChange();
  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await send("/account/delete");
      location.assign("/");
    });
  }
  return (
    <section>
      <h2>Delete the account</h2>
      <p>This deletes, at once and for good:</p>
      <ul>
        <li>your name, username and email address</li>
        <li>all provider keys, their caps and what was spent</li>
        <li>the keys of all apps, so your apps stop working</li>
        <li>the record of every call, and this list of changes</li>
      </ul>
      <p>
        <strong>Cancel your keys at the providers too.</strong> Our backups can still contain them,
        encrypted, until those expire.
      </p>
      <button type="button" className="danger" onClick={() => dialog.current?.showModal()}>
        Delete the account
      </button>
      <dialog ref={dialog} aria-labelledby="delete-title" onClose={() => setTyped("")}>
        <form onSubmit={submit}>
          <h2 id="delete-title">Delete everything?</h2>
          <p>Nobody can bring it back, and your apps stop working now.</p>
          <Field label={`Type "${WORD}" to go on`}>
            {(about) => (
              <input
                {...about}
                autoComplete="off"
                value={typed}
                onChange={(event) => setTyped(event.target.value)}
              />
            )}
          </Field>
          {problem && <Notice kind="bad">{problem}</Notice>}
          <div className="row">
            <button className="danger" disabled={busy || typed.trim().toLowerCase() !== WORD}>
              Delete everything
            </button>
            <button type="button" onClick={() => dialog.current?.close()}>
              Keep my account
            </button>
          </div>
        </form>
      </dialog>
    </section>
  );
}
