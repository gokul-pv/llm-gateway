import { useState } from "react";
import { type GatewayKey, type Me, type ProviderKey, type Usage as Sums, useLoad } from "../api";
import { byModel, months } from "../chart";
import { dollars } from "../money";
import { Called, Money, Show, Table, count, delay, meaning, plural } from "../parts";
import { Cap } from "./Cap";
import { DayChart } from "./DayChart";

const SHORT = new Intl.NumberFormat("en", { notation: "compact" });
const MONTH = new Intl.DateTimeFormat("en", { month: "long", year: "numeric", timeZone: "UTC" });
const VIEWS = { cost: "Cost", activity: "Activity" };
type View = keyof typeof VIEWS;

export function Usage({ me }: { me: Me }) {
  const [view, setView] = useState<View>("cost");
  const [month, setMonth] = useState(""); // empty: this one, also after midnight
  const [since, setSince] = useState<string | null>(null);
  const usage = useLoad<Sums>(month ? `/usage?month=${month}` : "/usage");
  const keys = useLoad<ProviderKey[]>("/provider-keys");
  const apps = useLoad<GatewayKey[]>("/gateway-keys");
  // Kept, so that the list of months stays the same while another month loads.
  if (usage.data && usage.data.since !== since) setSince(usage.data.since);
  return (
    <>
      <Show from={keys}>{(found) => <Start me={me} keys={found} apps={apps.data} />}</Show>
      <div className="heading">
        <fieldset className="choice">
          <legend className="hidden">Show</legend>
          {Object.entries(VIEWS).map(([each, title]) => (
            <label key={each}>
              <input type="radio" name="view" checked={each === view} onChange={() => setView(each as View)} />
              <span>{title}</span>
            </label>
          ))}
        </fieldset>
        <select aria-label="Month" value={month} onChange={(event) => setMonth(event.target.value)}>
          {months(since).map((each, index) => (
            <option key={each} value={index ? each : ""}>
              {MONTH.format(new Date(each))}
            </option>
          ))}
        </select>
      </div>
      <Show from={usage}>
        {(found) => (
          <>
            <Totals usage={found} />
            {view === "cost" && !month && keys.data && (
              <Caps me={me} keys={keys.data.filter((key) => !key.removed)} />
            )}
            {found.total.calls > 0 && (view === "cost" ? <Costs me={me} usage={found} /> : <Activity me={me} usage={found} />)}
          </>
        )}
      </Show>
      <p className="help">
        Days and months are in UTC. A call with a key that you marked free counts as $0 here.
      </p>
    </>
  );
}

/** What is still missing before the first call. */
function Start({ me, keys, apps }: { me: Me; keys: ProviderKey[]; apps: GatewayKey[] | undefined }) {
  const hasKey = keys.some((key) => !key.removed);
  const hasApp = apps?.some((app) => !app.cancelled_at);
  if (apps === undefined || (hasKey && hasApp)) return null;
  return (
    <section>
      <h2>Make your first call</h2>
      <ol className="steps">
        <li className={hasKey ? "done" : ""}>
          <a href="#/provider-keys">Add a provider key</a>
          {hasKey ? " (done)" : `, for example of ${me.providers[0]?.name}. Your apps never see it.`}
        </li>
        <li className={hasApp ? "done" : ""}>
          <a href="#/apps">Make a key for an app</a>
          {hasApp ? " (done)" : ". The page then shows how the app uses it."}
        </li>
      </ol>
    </section>
  );
}

function Caps({ me, keys }: { me: Me; keys: ProviderKey[] }) {
  if (!keys.length) return null;
  const name = (id: string) => me.providers.find((each) => each.id === id)?.name ?? id;
  return (
    <section>
      <h2>Spending this month</h2>
      <ul className="caps">
        {keys.map((key) => (
          <li key={key.id} className="box">
            <h3>{name(key.provider)}</h3>
            <Cap keyInfo={key} />
          </li>
        ))}
      </ul>
      <p className="help">
        A month begins on its first day in UTC. A call that is running counts with the most it can
        cost. The gateway sees only calls that go through it, so a cap set at the provider as well is
        a good second barrier.
      </p>
    </section>
  );
}

function Totals({ usage: { total } }: { usage: Sums }) {
  if (!total.calls) return <p className="empty">No calls in this month.</p>;
  return (
    <>
      <dl className="numbers">
        <div>
          <dt>Cost</dt>
          <dd>
            <Money nanos={total.cost_nanos} />
          </dd>
        </div>
        <div>
          <dt>Calls</dt>
          <dd>{count(total.calls)}</dd>
        </div>
        <div>
          <dt>Tokens in</dt>
          <dd>{count(total.input_tokens)}</dd>
        </div>
        <div>
          <dt>Tokens out</dt>
          <dd>{count(total.output_tokens)}</dd>
        </div>
      </dl>
      {total.running > 0 && (
        <p className="help">{plural(total.running, "call")} still running, not in the cost yet.</p>
      )}
    </>
  );
}

function Costs({ me, usage }: { me: Me; usage: Sums }) {
  return (
    <section>
      <h2>Where the money went</h2>
      <DayChart
        title="Cost for each day"
        days={usage.days.map((each) => each.day)}
        series={byModel(usage, "cost_nanos")}
        write={dollars}
        empty="No cost in this month."
      />
      <div className="two">
        <div>
          <h3>Cost for each app</h3>
          <Table label="Cost for each app">
            <thead>
              <tr>
                <th>App</th>
                <th className="number">Calls</th>
                <th className="number">Cost</th>
              </tr>
            </thead>
            <tbody>
              {usage.apps.map((app) => (
                <tr key={app.id}>
                  <AppName app={app} />
                  <td className="number">{count(app.calls)}</td>
                  <td className="number">
                    <Money nanos={app.cost_nanos} />
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th scope="row">All</th>
                <td className="number">{count(usage.total.calls)}</td>
                <td className="number">
                  <Money nanos={usage.total.cost_nanos} />
                </td>
              </tr>
            </tfoot>
          </Table>
        </div>
        <div>
          <h3>Cost for each model</h3>
          <Table label="Cost for each model">
            <thead>
              <tr>
                <th>Model</th>
                <th className="number">Calls</th>
                <th className="number">Cost</th>
              </tr>
            </thead>
            <tbody>
              {usage.models.map((each) => (
                <tr key={`${each.provider}/${each.model}`}>
                  <ModelName me={me} of={each} />
                  <td className="number">{count(each.calls)}</td>
                  <td className="number">
                    <Money nanos={each.cost_nanos} />
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      </div>
    </section>
  );
}

function Activity({ me, usage }: { me: Me; usage: Sums }) {
  const { total } = usage;
  const days = usage.days.map((each) => each.day);
  const tokens = [
    { name: "Out", colour: "var(--ink)", values: usage.days.map((each) => each.output_tokens) },
    { name: "In", colour: "var(--edge)", values: usage.days.map((each) => each.input_tokens) },
  ].filter((each) => each.values.some((value) => value > 0));
  const troubles = usage.statuses.filter((each) => each.status !== null && each.status >= 400);
  const unfinished = total.errors - troubles.reduce((sum, t) => sum + (t.status === 499 ? 0 : t.calls), 0);
  return (
    <section>
      <h2>What your apps did</h2>
      <div className="two">
        <DayChart
          title="Calls for each day"
          days={days}
          series={byModel(usage, "calls")}
          write={count}
          short={(value) => SHORT.format(value)}
          empty="No calls in this month."
        />
        <DayChart
          title="Tokens for each day"
          days={days}
          series={tokens}
          write={count}
          short={(value) => SHORT.format(value)}
          empty="No provider counted tokens in this month."
        />
      </div>
      <div className="two">
        <div>
          <h3>Models</h3>
          <Table label="Models">
            <thead>
              <tr>
                <th>Model</th>
                <th className="number">Calls</th>
                <th className="number">Tokens in</th>
                <th className="number">Tokens out</th>
                <th className="number">Typical wait</th>
              </tr>
            </thead>
            <tbody>
              {usage.models.map((each) => (
                <tr key={`${each.provider}/${each.model}`}>
                  <ModelName me={me} of={each} />
                  <td className="number">{count(each.calls)}</td>
                  <td className="number">{count(each.input_tokens)}</td>
                  <td className="number">{count(each.output_tokens)}</td>
                  <td className="number">{delay(each.median_ms)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
          {total.median_ms !== null && (
            <p className="help">
              The wait is the time to the first words of a good answer. Over all models, half came within{" "}
              {delay(total.median_ms)} and 95% within {delay(total.p95_ms)}.
            </p>
          )}
        </div>
        <div>
          <h3>Apps</h3>
          <Table label="Apps">
            <thead>
              <tr>
                <th>App</th>
                <th className="number">Calls</th>
                <th className="number">Errors</th>
              </tr>
            </thead>
            <tbody>
              {usage.apps.map((app) => (
                <tr key={app.id}>
                  <AppName app={app} />
                  <td className="number">{count(app.calls)}</td>
                  <td className="number">{count(app.errors)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      </div>
      {(troubles.length > 0 || unfinished > 0) && (
        <>
          <h3>What went wrong</h3>
          <Table label="What went wrong">
            <thead>
              <tr>
                <th>Status</th>
                <th>What it means</th>
                <th className="number">Calls</th>
              </tr>
            </thead>
            <tbody>
              {troubles.map((each) => (
                <tr key={each.status}>
                  <th scope="row">
                    <span className={each.status === 499 ? "" : "status"}>{each.status}</span>
                  </th>
                  <td>{meaning(each.status)}</td>
                  <td className="number">{count(each.calls)}</td>
                </tr>
              ))}
              {unfinished > 0 && (
                <tr>
                  <th scope="row">
                    <span className="status">No end</span>
                  </th>
                  <td>{meaning(null)}</td>
                  <td className="number">{count(unfinished)}</td>
                </tr>
              )}
            </tbody>
          </Table>
          <p>
            <a href="#/logs">See each call in the logs</a>
          </p>
        </>
      )}
    </section>
  );
}

function AppName({ app }: { app: Sums["apps"][number] }) {
  return (
    <th scope="row">
      {app.name ?? "Older calls"}
      {app.cancelled && <span className="tag">cancelled</span>}
    </th>
  );
}

function ModelName({ me, of: { provider, model } }: { me: Me; of: Sums["models"][number] }) {
  return (
    <th scope="row" className="name">
      <Called me={me} provider={provider} model={model} />
    </th>
  );
}
