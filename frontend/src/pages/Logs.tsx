import { useState } from "react";
import { type GatewayKey, type LoggedCall, type Me, useLoad } from "../api";
import { Money, Show, Table, count, delay, meaning, precise } from "../parts";

const CALLER_LEFT = 499;

export function Logs({ me }: { me: Me }) {
  const [filters, setFilters] = useState({ model: "", app: "", errors: false });
  const [trail, setTrail] = useState<string[]>([]); // the last call of each page before this one
  const asked = new URLSearchParams();
  if (filters.model) asked.set("model", filters.model);
  if (filters.app) asked.set("app", filters.app);
  if (filters.errors) asked.set("errors", "true");
  const filtered = asked.size > 0;
  const before = trail.at(-1);
  if (before) asked.set("before", before);
  const logs = useLoad<{ calls: LoggedCall[]; more: boolean }>(`/logs?${asked}`);
  const models = useLoad<string[]>("/logs/models");
  const apps = useLoad<GatewayKey[]>("/gateway-keys");
  const last = logs.data?.calls.at(-1);

  function filter(change: Partial<typeof filters>) {
    setFilters({ ...filters, ...change });
    setTrail([]);
  }

  return (
    <>
      <p className="lead">
        Every call of your apps, the newest first. We never store the text of a question or an answer.
      </p>
      <div className="bar-of-filters">
        <label>
          Model
          <select value={filters.model} onChange={(event) => filter({ model: event.target.value })}>
            <option value="">All models</option>
            {models.data?.map((each) => <option key={each}>{each}</option>)}
          </select>
        </label>
        <label>
          App
          <select value={filters.app} onChange={(event) => filter({ app: event.target.value })}>
            <option value="">All apps</option>
            {apps.data?.map((each) => (
              <option key={each.id} value={each.id}>
                {each.name}
              </option>
            ))}
          </select>
        </label>
        <label className="agree">
          <input
            type="checkbox"
            checked={filters.errors}
            onChange={(event) => filter({ errors: event.target.checked })}
          />
          Errors only
        </label>
      </div>
      <Show from={logs}>
        {({ calls }) =>
          calls.length ? (
            <Calls me={me} calls={calls} />
          ) : (
            <p className="empty">
              {filtered ? "No call fits these filters." : "No calls yet. They appear here at once."}
            </p>
          )
        }
      </Show>
      {/* Outside of the list, so that the keyboard stays on a button while a page loads. */}
      <div className="row pages">
        <button type="button" disabled={!trail.length} onClick={() => setTrail(trail.slice(0, -1))}>
          Newer
        </button>
        <button
          type="button"
          disabled={logs.data?.more === false}
          onClick={() => last && setTrail([...trail, last.id])}
        >
          Older
        </button>
        <button type="button" className="quiet" onClick={() => void logs.reload()}>
          Refresh
        </button>
      </div>
    </>
  );
}

function Calls({ me, calls }: { me: Me; calls: LoggedCall[] }) {
  const name = (id: string) => me.providers.find((each) => each.id === id)?.name ?? id;
  return (
    <Table label="Calls">
      <thead>
        <tr>
          <th>Time</th>
          <th>Status</th>
          <th>Model</th>
          <th>App</th>
          <th className="number">First words after</th>
          <th className="number">Finished after</th>
          <th className="number">Tokens in</th>
          <th className="number">Tokens out</th>
          <th className="number">Cost</th>
        </tr>
      </thead>
      <tbody>
        {calls.map((call) => (
          <tr key={call.id}>
            <th scope="row" className="when">
              <time dateTime={call.at}>{precise(call.at)}</time>
            </th>
            <td>
              <Status call={call} />
            </td>
            <td className="name">
              {call.model ? (
                <code>{`${call.provider}/${call.model}`}</code>
              ) : call.provider ? (
                `${name(call.provider)}, model not known`
              ) : (
                "Unknown provider"
              )}
              {call.backup && <span className="tag">backup</span>}
            </td>
            <td className="name">{call.app ?? "Older call"}</td>
            <td className="number">{delay(call.delay_ms)}</td>
            <td className="number">{delay(call.total_ms)}</td>
            <td className="number">{call.input_tokens === null ? "–" : count(call.input_tokens)}</td>
            <td className="number">{call.output_tokens === null ? "–" : count(call.output_tokens)}</td>
            <td className="number">{call.cost_nanos === null ? "–" : <Money nanos={call.cost_nanos} />}</td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

/** A good call is quiet, so that a failed one is seen at once. */
function Status({ call }: { call: LoggedCall }) {
  if (call.failed)
    return (
      <>
        <span className="status">{call.status ?? "No end"}</span>
        <p className="why">{meaning(call.status)}</p>
      </>
    );
  if (call.status === null) return "Running";
  if (call.status === CALLER_LEFT)
    return (
      <>
        {call.status}
        <p className="why">{meaning(call.status)}</p>
      </>
    );
  return <span className="fine">{call.status}</span>;
}
