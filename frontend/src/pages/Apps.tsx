import { type FormEvent, useState } from "react";
import { type GatewayKey, type Me, send, useLoad } from "../api";
import { Ask, Copy, Field, Notice, Show, Table, time, useChange } from "../parts";

type Created = GatewayKey & { key: string };

export function Apps({ me }: { me: Me }) {
  const apps = useLoad<GatewayKey[]>("/gateway-keys");
  const [made, setMade] = useState<Created>();
  const [name, setName] = useState("");
  const { busy, problem, run } = useChange();
  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      setMade(await send<Created>("/gateway-keys", { name }));
      setName("");
      await apps.reload();
    });
  }
  return (
    <>
      <p className="lead">
        Each app gets a key of its own. So you see what each one costs, and can stop one without the
        others. An app never sees your provider keys.
      </p>
      {made && <NewKey me={me} made={made} close={() => setMade(undefined)} />}
      <section>
        <h2>Make a key</h2>
        <form onSubmit={submit} aria-label="Make a key for an app">
          <Field label="Name of the app">
            {(about) => (
              <input
                {...about}
                required
                maxLength={100}
                autoComplete="off"
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            )}
          </Field>
          {problem && <Notice kind="bad">{problem}</Notice>}
          <button className="primary" disabled={busy}>
            Make key
          </button>
        </form>
      </section>
      <section>
        <h2>Your apps</h2>
        <Show from={apps}>
          {(found) =>
            found.length ? (
              <Table label="Your apps">
                <thead>
                  <tr>
                    <th>App</th>
                    <th>Made</th>
                    <th>Key</th>
                  </tr>
                </thead>
                <tbody>
                  {found.map((app) => (
                    <tr key={app.id}>
                      <th scope="row">{app.name}</th>
                      <td>{time(app.created_at)}</td>
                      <td>
                        {app.cancelled_at ? (
                          `Cancelled ${time(app.cancelled_at)}`
                        ) : (
                          <Ask
                            label="Cancel key"
                            about={`of ${app.name}`}
                            question={`Cancel the key of ${app.name}? The app is refused at once, and the key never works again.`}
                            yes="Cancel the key"
                            change={async () => {
                              await send(`/gateway-keys/${app.id}/cancel`);
                              await apps.reload();
                            }}
                          />
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            ) : (
              <p className="empty">No app has a key yet. Make the first one above.</p>
            )
          }
        </Show>
      </section>
    </>
  );
}

function NewKey({ me, made, close }: { me: Me; made: Created; close: () => void }) {
  const example = `from openai import OpenAI

client = OpenAI(base_url="${me.gateway_url}/v1", api_key="YOUR KEY")
answer = client.chat.completions.create(
    model="provider/model",  # copy a name on the page Prices
    messages=[{"role": "user", "content": "Hello"}],
)`;
  return (
    <section className="new-key" aria-label={`The key of ${made.name}`}>
      <h2>The key of {made.name}</h2>
      <p>
        <strong>Copy it now.</strong> We store only a fingerprint of it, so nobody can show it again.
      </p>
      <p className="copy">
        <code>{made.key}</code> <Copy text={made.key} label="Copy the key" />
      </p>
      <p>Your app needs two changes, the address and the key:</p>
      <pre tabIndex={0} aria-label="Example in Python">
        {example}
      </pre>
      <button type="button" onClick={close}>
        I have copied it
      </button>
    </section>
  );
}
