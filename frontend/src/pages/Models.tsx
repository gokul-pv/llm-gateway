import { type FormEvent, useState } from "react";
import { type Me, type Model, type ProviderKey, send, useLoad } from "../api";
import { readDollars } from "../money";
import { Copy, Field, Money, Notice, Show, Table, count, useChange } from "../parts";

const SHOWN = 100;

export function Models({ me }: { me: Me }) {
  const models = useLoad<Model[]>("/models");
  const keys = useLoad<ProviderKey[]>("/provider-keys");
  return (
    <>
      <p className="lead">
        An app names the model in each call. It can use every model of a provider whose key you stored.
        Copy the name into your app.
      </p>
      <Show from={keys}>
        {(stored) => (
          <Show from={models}>
            {(found) => (
              <>
                <List me={me} models={found} keys={stored} reload={models.reload} />
                <Other me={me} models={found} keys={stored} reload={models.reload} />
              </>
            )}
          </Show>
        )}
      </Show>
    </>
  );
}

interface Known {
  me: Me;
  models: Model[];
  keys: ProviderKey[];
  reload: () => Promise<void>;
}

function List({ me, models, keys, reload }: Known) {
  const stored = keys.filter((key) => !key.removed).map((key) => key.provider);
  const [search, setSearch] = useState("");
  const [provider, setProvider] = useState(stored.length ? "mine" : "all");
  const words = search.toLowerCase().split(/\s+/);
  const found = models.filter(
    (each) =>
      (provider === "all" || (provider === "mine" ? stored.includes(each.provider) : each.provider === provider)) &&
      words.every((word) => `${each.provider}/${each.model}`.toLowerCase().includes(word)),
  );
  return (
    <section>
      <h2>Models</h2>
      <div className="filters">
        <Field label="Search">
          {(about) => (
            <input
              {...about}
              type="search"
              autoComplete="off"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          )}
        </Field>
        <Field label="Provider">
          {(about) => (
            <select {...about} value={provider} onChange={(event) => setProvider(event.target.value)}>
              <option value="mine">With a stored key</option>
              <option value="all">All</option>
              {me.providers.map((each) => (
                <option key={each.id} value={each.id}>
                  {each.name}
                </option>
              ))}
            </select>
          )}
        </Field>
      </div>
      <p className="help" role="status">
        {found.length > SHOWN
          ? `${count(found.length)} models, the first ${SHOWN} are shown. Search to see others.`
          : `${count(found.length)} ${found.length === 1 ? "model" : "models"}`}
      </p>
      {found.length > 0 && (
        <Table label="Models">
          <thead>
            <tr>
              <th>Name for your app</th>
              <th className="number">Input</th>
              <th className="number">Output</th>
              <th>Price from</th>
            </tr>
          </thead>
          <tbody>
            {found.slice(0, SHOWN).map((each) => (
              <Row key={`${each.provider}/${each.model}`} model={each} reload={reload} />
            ))}
          </tbody>
        </Table>
      )}
      <p className="help">
        Prices are in dollars for a million tokens. NVIDIA publishes none: it bills nothing for tokens and
        limits the number of calls. Models without a price work with a key that you marked free. A provider can change them at any time, and a cap is
        only as right as the price.
      </p>
    </section>
  );
}

function Row({ model, reload }: { model: Model; reload: () => Promise<void> }) {
  const name = `${model.provider}/${model.model}`;
  const { busy, problem, run } = useChange();
  const called = (
    <th scope="row" className="copy">
      <code>{name}</code> <Copy text={name} label={`Copy ${name}`} />
    </th>
  );
  if (!model.prices.length) {
    return (
      <tr>
        {called}
        <td colSpan={3}>No price published</td>
      </tr>
    );
  }
  return (
    <tr>
      {called}
      {(["input_nanos_per_million", "output_nanos_per_million"] as const).map((kind) => (
        <td key={kind} className="number">
          {model.prices.map((step) => (
            <div key={step.above_tokens}>
              <Money nanos={step[kind]} />
              {step.above_tokens > 0 && (
                <span className="help"> above {count(step.above_tokens)} input tokens</span>
              )}
            </div>
          ))}
        </td>
      ))}
      <td>
        {model.own_price ? (
          <>
            You{" "}
            <button
              type="button"
              className="quiet small"
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  await send(`/own-prices/${model.own_price}/remove`);
                  await reload();
                })
              }
            >
              Remove <span className="hidden">your price for {name}</span>
            </button>
            {problem && <Notice kind="bad">{problem}</Notice>}
          </>
        ) : (
          <Source address={model.source} />
        )}
      </td>
    </tr>
  );
}

/** Only an https address becomes a link. */
function Source({ address }: { address: string | null }) {
  if (!address || !URL.canParse(address) || new URL(address).protocol !== "https:") return address;
  return (
    <a href={address} target="_blank" rel="noreferrer">
      {new URL(address).hostname}
    </a>
  );
}

function Other({ me, models, keys, reload }: Known) {
  const [provider, setProvider] = useState(me.providers[0]?.id ?? "");
  const [model, setModel] = useState("");
  const [input, setInput] = useState("");
  const [output, setOutput] = useState("");
  const [said, setSaid] = useState<string>();
  const [wrong, setWrong] = useState<{ input?: string; output?: string }>({});
  const { busy, problem, run } = useChange();
  const known = models.find((each) => each.provider === provider && each.model === model.trim());
  const key = keys.find((each) => each.provider === provider && !each.removed);
  const providerName = me.providers.find((each) => each.id === provider)?.name;
  const name = `${provider}/${model.trim()}`;
  function submit(event: FormEvent) {
    event.preventDefault();
    const [first, second] = [readDollars(input), readDollars(output)];
    const help = "Enter an amount in dollars, such as 0.25.";
    setWrong({ ...(!first && { input: help }), ...(!second && { output: help }) });
    if (!first || !second) return;
    void run(async () => {
      await send("/own-prices", {
        provider,
        model: model.trim(),
        input_nanos_per_million: first,
        output_nanos_per_million: second,
      });
      setSaid(`Saved your price for ${name}.`);
      setModel("");
      setInput("");
      setOutput("");
      await reload();
    });
  }
  return (
    <section>
      <h2>Any other model</h2>
      <p>
        With a free key, an app can use it at once. With a paid key, we need its price first, because
        we stop a call before it costs too much.
      </p>
      <form onSubmit={submit} aria-label="Another model">
        <Field label="Provider">
          {(about) => (
            <select {...about} value={provider} onChange={(event) => setProvider(event.target.value)}>
              {me.providers.map((each) => (
                <option key={each.id} value={each.id}>
                  {each.name}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Model, as the provider writes it">
          {(about) => (
            <input
              {...about}
              required
              autoComplete="off"
              spellCheck={false}
              maxLength={180}
              value={model}
              onChange={(event) => {
                setModel(event.target.value);
                setSaid(undefined);
              }}
            />
          )}
        </Field>
        {model.trim() && (
          <p className="copy">
            Name for your app: <code>{name}</code> <Copy text={name} label={`Copy ${name}`} />
          </p>
        )}
        {known?.source ? (
          <Notice kind="info">We know the price of this model. It is in the list above.</Notice>
        ) : key?.free ? (
          <Notice kind="info">
            Your {providerName} key is marked free, so this model needs no price.
          </Notice>
        ) : (
          <>
            {!key && <Notice kind="info">There is no {providerName} key yet. Your apps need one.</Notice>}
            <div className="filters">
              <Field label="Input, dollars for a million tokens" problem={wrong.input}>
                {(about) => (
                  <input
                    {...about}
                    inputMode="decimal"
                    autoComplete="off"
                    required
                    value={input}
                    onChange={(event) => setInput(event.target.value)}
                  />
                )}
              </Field>
              <Field label="Output, dollars for a million tokens" problem={wrong.output}>
                {(about) => (
                  <input
                    {...about}
                    inputMode="decimal"
                    autoComplete="off"
                    required
                    value={output}
                    onChange={(event) => setOutput(event.target.value)}
                  />
                )}
              </Field>
            </div>
            <Notice kind="warn">
              Your cap is only as right as this price. If the model has several prices, enter the
              highest ones.
            </Notice>
            {problem && <Notice kind="bad">{problem}</Notice>}
            <button className="primary" disabled={busy}>
              Save price
            </button>
          </>
        )}
        <p role="status">{said}</p>
      </form>
    </section>
  );
}
