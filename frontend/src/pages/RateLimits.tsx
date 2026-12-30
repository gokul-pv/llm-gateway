import { type Me, type ModelLimits, useLoad } from "../api";
import { Called, Meter, Show, Table, count, plural, precise } from "../parts";

export function RateLimits({ me }: { me: Me }) {
  const limits = useLoad<ModelLimits[]>("/rate-limits");
  return (
    <>
      <p className="lead">
        How close each model came to the limits of its provider, for calls of the last 24 hours. The
        closest one is first.
      </p>
      <Show from={limits}>
        {(found) =>
          found.length ? (
            <Models me={me} models={[...found].sort((a, b) => share(b) - share(a))} />
          ) : (
            <p className="empty">No calls in the last 24 hours. A provider tells its limits with an answer.</p>
          )
        }
      </Show>
      <div className="row">
        <button type="button" onClick={() => void limits.reload()}>
          Refresh
        </button>
      </div>
      <p className="help">
        Used and allowed are the provider&apos;s own numbers at the time of that answer, so they include
        calls that did not go through the gateway. A limit for a minute is free again soon after. The
        busiest minute is our own count.
      </p>
      <Published me={me} />
    </>
  );
}

/** What the providers' own pages said on the day in the text below. */
const PUBLISHED: Record<string, { says: string; address: string }> = {
  openai: {
    says: "Sends them with each answer. They depend on the model and on your usage tier.",
    address: "https://platform.openai.com/settings/organization/limits",
  },
  gemini: {
    says: "Shows them only in AI Studio.",
    address: "https://aistudio.google.com/rate-limit",
  },
  nvidia: {
    says: "Up to 40 calls a minute and 10,000 a day. Some models allow fewer.",
    address: "https://build.nvidia.com/faq",
  },
  groq: {
    says: "Sends them with each answer: calls for a day, tokens for a minute.",
    address: "https://console.groq.com/settings/limits",
  },
  openrouter: {
    says:
      "Models whose name ends in “:free”: 20 calls a minute, and 50 a day. The 50 become 1,000 once you have " +
      "bought 10 credits. It names no number for other models.",
    address: "https://openrouter.ai/docs/api-reference/limits",
  },
  wandb: {
    says: "Limits how many calls run at the same time, for each project and user. It names no number.",
    address: "https://docs.coreweave.com/products/inference/serverless/usage-limits",
  },
};

function Published({ me }: { me: Me }) {
  return (
    <section>
      <h2>What each provider publishes</h2>
      <Table label="What each provider publishes">
        <thead>
          <tr>
            <th>Provider</th>
            <th>Limits</th>
          </tr>
        </thead>
        <tbody>
          {me.providers.map((each) => {
            const found = PUBLISHED[each.id];
            return (
              <tr key={each.id}>
                <th scope="row">{each.name}</th>
                <td>
                  {found?.says ?? "We have not looked this up."}{" "}
                  {found && (
                    <a href={found.address} target="_blank" rel="noreferrer">
                      {new URL(found.address).hostname}
                    </a>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </Table>
      <p className="help">
        Read on 30 December 2026. These are general numbers, not yours: your account can have others.
      </p>
    </section>
  );
}

const part = (left: number | null, most: number | null) =>
  left === null || !most ? 0 : (most - left) / most;
const share = (of: ModelLimits) =>
  Math.max(part(of.requests_left, of.requests_limit), part(of.tokens_left, of.tokens_limit));

function Models({ me, models }: { me: Me; models: ModelLimits[] }) {
  return (
    <Table label="Rate limits">
      <thead>
        <tr>
          <th>Model</th>
          <th>Requests used</th>
          <th>Tokens used</th>
          <th>As of</th>
          <th className="number">Our busiest minute</th>
        </tr>
      </thead>
      <tbody>
        {models.map((each) => (
          <tr key={`${each.provider}/${each.model}`}>
            <th scope="row" className="name">
              <Called me={me} provider={each.provider} model={each.model} />
            </th>
            {each.at === null ? (
              <td colSpan={3}>
                {me.providers.find((of) => of.id === each.provider)?.name} did not send its limits. What it
                publishes is below.
              </td>
            ) : (
              <>
                <td>
                  <Limit
                    label={`Requests used of ${each.model}`}
                    left={each.requests_left}
                    most={each.requests_limit}
                    per={each.requests_window}
                  />
                </td>
                <td>
                  <Limit
                    label={`Tokens used of ${each.model}`}
                    left={each.tokens_left}
                    most={each.tokens_limit}
                    per={each.tokens_window}
                  />
                </td>
                <td className="when">
                  <time dateTime={each.at}>{precise(each.at)}</time>
                </td>
              </>
            )}
            <td className="number">
              {plural(each.most_calls, "call")}
              <br />
              {plural(each.most_tokens, "token")}
            </td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

function Limit(props: { label: string; left: number | null; most: number | null; per: string | null }) {
  const { label, left, most, per } = props;
  if (most === null) return "Not told";
  return (
    <div className="limit">
      <span className="amounts">
        {left === null ? "Allowed: " : `${count(most - left)} of `}
        {count(most)}
      </span>
      {left !== null && <Meter label={label} most={most} used={most - left} />}
      <span className="help">{per ? `for each ${per}` : "time window not known"}</span>
    </div>
  );
}
