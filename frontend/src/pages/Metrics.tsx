import { useState } from "react";
import { type Metrics as Steps, type ModelLimits, useLoad } from "../api";
import { type ModelSteps, byOutcome, ofEachModel } from "../chart";
import { Show, compact, count } from "../parts";
import { BarChart } from "./BarChart";
import { Filters } from "./Filters";

const PERIODS = { "30m": "30 minutes", "6h": "6 hours", "24h": "24 hours", "7d": "7 days" };
type Period = keyof typeof PERIODS;
const MODELS = 4; // more would be a wall of charts
const HOUR = { hour: "numeric", minute: "2-digit" } as const;

export function Metrics() {
  const [period, setPeriod] = useState<Period>("30m");
  const [filters, setFilters] = useState({ model: "", app: "" });
  const [wanted, setWanted] = useState(true);
  const asked = new URLSearchParams({ period });
  if (filters.model) asked.set("model", filters.model);
  if (filters.app) asked.set("app", filters.app);
  const metrics = useLoad<Steps>(`/metrics?${asked}`);
  const limits = useLoad<ModelLimits[]>("/rate-limits");
  // Only a limit for the time of one bar may stand beside the bars.
  const fits = period === "30m" ? (limits.data ?? []).filter((each) => minutes(each).some(Boolean)) : [];
  return (
    <>
      <div className="heading">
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
        <button
          type="button"
          onClick={() => {
            void metrics.reload();
            void limits.reload();
          }}
        >
          Refresh
        </button>
      </div>
      <div className="bar-of-filters">
        <Filters value={filters} change={(to) => setFilters({ ...filters, ...to })} />
        {fits.length > 0 && (
          <label className="agree">
            <input type="checkbox" checked={wanted} onChange={(event) => setWanted(event.target.checked)} />
            Show limits
          </label>
        )}
      </div>
      <Show from={metrics}>
        {(found) => <Charts metrics={found} period={period} limits={wanted ? fits : []} />}
      </Show>
      <p className="help">
        Times are yours. The last bar is still growing. A provider&apos;s limit is drawn only if it is for
        one minute, like the bars of the last 30 minutes. For all others, see{" "}
        <a href="#/rate-limits">Rate limits</a>.
      </p>
    </>
  );
}

const minutes = (of: ModelLimits) => [
  of.requests_window === "minute" ? of.requests_limit : null,
  of.tokens_window === "minute" ? of.tokens_limit : null,
];

function Charts(props: { metrics: Steps; period: Period; limits: ModelLimits[] }) {
  const { metrics, period, limits } = props;
  const outcomes = byOutcome(metrics);
  if (!outcomes.length) return <p className="empty">No calls in the last {PERIODS[period]}.</p>;
  const long = period === "24h" || period === "7d";
  const steps = metrics.steps.map((each) =>
    new Date(each).toLocaleString("en", long ? { ...HOUR, month: "short", day: "numeric" } : HOUR),
  );
  const models = ofEachModel(metrics);
  return (
    <>
      <BarChart title="Calls by result" first="From" steps={steps} series={outcomes} write={count} />
      {models.slice(0, MODELS).map((each) => (
        <Model key={each.name} of={each} steps={steps} limits={limits} />
      ))}
      {models.length > MODELS && (
        <p className="help">
          Only the {MODELS} models with the most calls are shown. Choose another one above.
        </p>
      )}
    </>
  );
}

function Model({ of, steps, limits }: { of: ModelSteps; steps: string[]; limits: ModelLimits[] }) {
  const found = limits.find((each) => `${each.provider}/${each.model}` === of.name);
  const [requests, tokens] = found ? minutes(found) : [];
  return (
    <section aria-label={of.name}>
      <h2>
        <code>{of.name}</code>
      </h2>
      <div className="two">
        <BarChart title="Calls" first="From" steps={steps} series={of.calls} write={count} limit={requests} />
        <BarChart
          title="Tokens"
          first="From"
          steps={steps}
          series={of.tokens}
          write={count}
          short={compact}
          limit={tokens}
          empty="No provider counted tokens in this time."
        />
      </div>
    </section>
  );
}
