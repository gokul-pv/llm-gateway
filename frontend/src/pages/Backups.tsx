import { type FormEvent, useState } from "react";
import { type Fallback, type Me, type Model, type ProviderKey, send, useLoad } from "../api";
import { Ask, Field, Notice, Show, Table, useChange } from "../parts";

export function Backups({ me }: { me: Me }) {
  const backups = useLoad<Fallback[]>("/fallbacks");
  const models = useLoad<Model[]>("/models");
  const keys = useLoad<ProviderKey[]>("/provider-keys");
  // Undefined while we do not know it: then the page must not say that a key is missing.
  const noKey = (id: string | undefined) =>
    keys.data && !keys.data.some((key) => key.provider === id && !key.removed);
  const names = (models.data ?? []).map((each) => `${each.provider}/${each.model}`);
  return (
    <>
      <p className="lead">
        If a provider fails before it answers, the gateway can send the same call to a model of another
        provider. Without a backup, no text ever goes to a second company.
      </p>
      <Show from={backups}>
        {(found) => (
          <section>
            <h2>Your backups</h2>
            {found.length ? (
              <Table label="Your backups">
                <thead>
                  <tr>
                    <th>If this model fails</th>
                    <th>this one gets the call</th>
                    <th>Its text goes to</th>
                    <th>Change</th>
                  </tr>
                </thead>
                <tbody>
                  {found.map((each) => (
                    <tr key={each.id}>
                      <th scope="row">
                        <code>{each.model}</code>
                      </th>
                      <td>
                        <code>{each.backup}</code>
                        {noKey(provider(me, each.backup)?.id) && (
                          <p className="problem">Not used: there is no key of this provider.</p>
                        )}
                      </td>
                      <td>{provider(me, each.backup)?.company}</td>
                      <td>
                        <Ask
                          label="Remove"
                          about={`the backup of ${each.model}`}
                          question={`Remove the backup of ${each.model}? If its provider fails, your app gets the error.`}
                          yes="Remove the backup"
                          change={async () => {
                            await send(`/fallbacks/${each.id}/remove`);
                            await backups.reload();
                          }}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : (
              <p className="empty">No model has a backup. If its provider fails, your app gets the error.</p>
            )}
          </section>
        )}
      </Show>
      <Choose me={me} names={names} noKey={noKey} reload={backups.reload} />
    </>
  );
}

function provider(me: Me, model: string) {
  const [id, ...rest] = model.trim().split("/");
  return rest.join("/") ? me.providers.find((each) => each.id === id) : undefined;
}

function Choose(props: {
  me: Me;
  names: string[];
  noKey: (provider: string | undefined) => boolean | undefined;
  reload: () => Promise<void>;
}) {
  const { me, names, noKey, reload } = props;
  const [model, setModel] = useState("");
  const [backup, setBackup] = useState("");
  const [agreed, setAgreed] = useState(false);
  const { busy, problem, run } = useChange();
  const [first, second] = [provider(me, model), provider(me, backup)];
  const same = first && first === second;
  const wrong = (text: string, found: unknown) =>
    text.includes("/") && !found ? "We do not know this provider. Write provider/model." : undefined;
  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await send("/fallbacks", { model: model.trim(), backup: backup.trim() });
      setModel("");
      setBackup("");
      setAgreed(false);
      await reload();
    });
  }
  const field = (value: string, change: (value: string) => void) => (about: object) => (
    <input
      {...about}
      list="known-models"
      required
      autoComplete="off"
      spellCheck={false}
      placeholder="provider/model"
      value={value}
      onChange={(event) => {
        change(event.target.value);
        setAgreed(false); // it was for another company
      }}
    />
  );
  return (
    <section>
      <h2>Choose a backup</h2>
      <form onSubmit={submit} aria-label="Choose a backup">
        <datalist id="known-models">
          {names.map((name) => (
            <option key={name} value={name} />
          ))}
        </datalist>
        <Field label="Model" problem={wrong(model, first)}>
          {field(model, setModel)}
        </Field>
        <Field
          label="Backup"
          problem={same ? "Choose another provider. This one has just failed." : wrong(backup, second)}
          help="The cap of its provider key counts for the call."
        >
          {field(backup, setBackup)}
        </Field>
        {first && second && !same && (
          <Notice kind="warn">
            <p>
              If {first.name} fails, <strong>{second.company}</strong> gets the whole text of the call:
              every message, and what your app added to it.
            </p>
            <label className="agree">
              <input
                type="checkbox"
                required
                checked={agreed}
                onChange={(event) => setAgreed(event.target.checked)}
              />
              <span>{second.company} may get these texts</span>
            </label>
          </Notice>
        )}
        {second && !same && noKey(second.id) && (
          <Notice kind="info">
            There is no {second.name} key yet. The backup is used only after{" "}
            <a href="#/provider-keys">you add one</a>.
          </Notice>
        )}
        {problem && <Notice kind="bad">{problem}</Notice>}
        <button className="primary" disabled={busy || !first || !second || same || !agreed}>
          Use this backup
        </button>
      </form>
    </section>
  );
}
