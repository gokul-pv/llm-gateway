import { useState } from "react";
import { type GatewayKey, type Me, type ProviderKey, type Usage, useLoad } from "../api";
import { exactDollars } from "../money";
import { Money, Show, Table, count, plural } from "../parts";
import { Cap } from "./Cap";
import { DayChart } from "./DayChart";

const PERIODS = { today: "Today", week: "7 days", month: "This month", "last-month": "Last month" };
type Period = keyof typeof PERIODS;

export function Overview({ me }: { me: Me }) {
  const [period, setPeriod] = useState<Period>("month");
  const usage = useLoad<Usage>(`/usage?period=${period}`);
  const keys = useLoad<ProviderKey[]>("/provider-keys");
  const apps = useLoad<GatewayKey[]>("/gateway-keys");
  return (
    <>
      <Show from={keys}>
        {(found) => (
          <>
            <Start me={me} keys={found} apps={apps.data} />
            <Caps me={me} keys={found.filter((key) => !key.removed)} />
          </>
        )}
      </Show>
      <section>
        <div className="heading">
          <h2>Calls</h2>
          <fieldset className="choice">
            <legend className="hidden">Period</legend>
            {Object.entries(PERIODS).map(([each, title]) => (
              <label key={each}>
                <input
                  type="radio"
                  name="period"
                  checked={each === period}
                  onChange={() => setPeriod(each as Period)}
                />
                <span>{title}</span>
              </label>
            ))}
          </fieldset>
        </div>
        <Show from={usage}>{(found) => <Numbers me={me} usage={found} />}</Show>
      </section>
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

function Numbers({ me, usage }: { me: Me; usage: Usage }) {
  const { total } = usage;
  const name = (id: string | null) => me.providers.find((each) => each.id === id)?.name ?? id;
  if (!total.calls) return <p className="empty">No calls in this period.</p>;
  const troubles = usage.statuses.filter((each) => each.status !== null && each.status >= 400);
  const unfinished = total.errors - troubles.reduce((sum, t) => sum + (t.status === 499 ? 0 : t.calls), 0);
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
          <dt>Errors</dt>
          <dd>{count(total.errors)}</dd>
        </div>
        <div>
          <dt>Typical wait for the first words</dt>
          <dd>{delay(total.median_ms)}</dd>
        </div>
        <div>
          <dt>95% waited less than</dt>
          <dd>{delay(total.p95_ms)}</dd>
        </div>
      </dl>
      {total.running > 0 && (
        <p className="help">{plural(total.running, "call")} still running, not in the cost yet.</p>
      )}
      {usage.days.length > 1 && <DayChart days={usage.days} />}
      <div className="two">
        <div>
          <h3>Cost for each app</h3>
          <Table label="Cost for each app">
            <thead>
              <tr>
                <th>App</th>
                <th className="number">Calls</th>
                <th className="number">Errors</th>
                <th className="number">Cost</th>
              </tr>
            </thead>
            <tbody>
              {usage.apps.map((app) => (
                <tr key={app.id}>
                  <th scope="row">
                    {app.name ?? "Older calls"}
                    {app.cancelled && <span className="tag">cancelled</span>}
                  </th>
                  <td className="number">{count(app.calls)}</td>
                  <td className="number">{count(app.errors)}</td>
                  <td className="number">
                    <Money nanos={app.cost_nanos} />
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th scope="row">All</th>
                <td className="number">{count(total.calls)}</td>
                <td className="number">{count(total.errors)}</td>
                <td className="number" title={exactDollars(total.cost_nanos)}>
                  <Money nanos={total.cost_nanos} />
                </td>
              </tr>
            </tfoot>
          </Table>
        </div>
        <div>
          <h3>Models</h3>
          <Table label="Models">
            <thead>
              <tr>
                <th>Model</th>
                <th className="number">Calls</th>
                <th className="number">Typical wait</th>
                <th className="number">Cost</th>
              </tr>
            </thead>
            <tbody>
              {usage.models.map((each) => (
                <tr key={`${each.provider}/${each.model}`}>
                  <th scope="row">
                    {each.model ? (
                      <code>{`${each.provider}/${each.model}`}</code>
                    ) : each.provider ? (
                      `${name(each.provider)}, refused`
                    ) : (
                      "Unknown provider"
                    )}
                  </th>
                  <td className="number">{count(each.calls)}</td>
                  <td className="number">{delay(each.median_ms)}</td>
                  <td className="number">
                    <Money nanos={each.cost_nanos} />
                  </td>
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
                    <span className="status">{each.status}</span>
                  </th>
                  <td>{MEANING[each.status ?? 0] ?? "The provider refused the call."}</td>
                  <td className="number">{count(each.calls)}</td>
                </tr>
              ))}
              {unfinished > 0 && (
                <tr>
                  <th scope="row">none</th>
                  <td>The gateway stopped in the middle of the call. It is charged in full.</td>
                  <td className="number">{count(unfinished)}</td>
                </tr>
              )}
            </tbody>
          </Table>
        </>
      )}
    </>
  );
}

const delay = (ms: number | null) =>
  ms === null ? "–" : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
