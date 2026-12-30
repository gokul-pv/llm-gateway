import { type FormEvent, type RefObject, useRef, useState } from "react";
import { type Me, type Model, type ModelLimits, send, useLoad } from "../api";
import { readCount } from "../count";
import { Ask, Called, Field, Meter, Notice, Show, Table, count, plural, precise, useChange } from "../parts";

export function RateLimits({ me }: { me: Me }) {
  const limits = useLoad<ModelLimits[]>("/rate-limits");
  const [model, setModel] = useState("");
  const field = useRef<HTMLInputElement>(null);
  function enter(name: string) {
    setModel(name);
    field.current?.focus();
  }
  return (
    <>
      <p className="lead">
        How close each model came to the limits of its provider, for calls of the last 24 hours. The
        closest one is first.
      </p>
      <Show from={limits}>
        {(found) =>
          found.length ? (
            <Models
              me={me}
              models={[...found].sort((a, b) => share(b) - share(a))}
              enter={enter}
              reload={limits.reload}
            />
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
        With a time under “As of”, the numbers are the provider&apos;s own, so they include calls that did
        not go through the gateway. With “Our count”, you entered the limit and only calls through the
        gateway count. A limit for a minute is free again soon after.
      </p>
      <Enter model={model} setModel={setModel} field={field} reload={limits.reload} />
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
    says:
      "Does not send them, and shows those of your project only in AI Studio. Copy them from there into " +
      "the form above.",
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

/** A number of the user is only for a provider that sends none itself. */
const isOwn = (of: ModelLimits) => of.at === null && of.own_limits !== null;
const used = (left: number | null, most: number | null) =>
  left === null || most === null ? null : most - left;
const part = (taken: number | null, most: number | null) => (taken === null || !most ? 0 : taken / most);
const share = (of: ModelLimits) =>
  isOwn(of)
    ? Math.max(
        part(of.calls_today, of.calls_a_day),
        part(of.most_calls, of.calls_a_minute),
        part(of.most_limited_tokens, of.tokens_a_minute),
      )
    : Math.max(
        part(used(of.requests_left, of.requests_limit), of.requests_limit),
        part(used(of.tokens_left, of.tokens_limit), of.tokens_limit),
      );
const per = (window: string | null) => (window ? `for each ${window}` : "time window not known");

function Models(props: {
  me: Me;
  models: ModelLimits[];
  enter: (model: string) => void;
  reload: () => Promise<void>;
}) {
  const { me, models, enter, reload } = props;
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
            {isOwn(each) ? (
              <Own of={each} enter={enter} reload={reload} />
            ) : each.at === null ? (
              <td colSpan={3}>
                {me.providers.find((of) => of.id === each.provider)?.name} did not send its limits.{" "}
                <button
                  type="button"
                  className="link"
                  onClick={() => enter(`${each.provider}/${each.model}`)}
                >
                  Enter them <span className="hidden">for {each.model}</span>
                </button>
              </td>
            ) : (
              <>
                <td>
                  <Limit
                    label={`Requests used of ${each.model}`}
                    used={used(each.requests_left, each.requests_limit)}
                    most={each.requests_limit}
                    per={per(each.requests_window)}
                  />
                </td>
                <td>
                  <Limit
                    label={`Tokens used of ${each.model}`}
                    used={used(each.tokens_left, each.tokens_limit)}
                    most={each.tokens_limit}
                    per={per(each.tokens_window)}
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

/** Our own count beside the limits that the user entered. */
function Own(props: { of: ModelLimits; enter: (model: string) => void; reload: () => Promise<void> }) {
  const { of, enter, reload } = props;
  const name = `${of.provider}/${of.model}`;
  const google = of.provider === "gemini"; // it has rules of its own for a day and for tokens
  return (
    <>
      <td>
        {of.calls_a_day !== null && (
          <Limit
            label={`Calls today of ${of.model}`}
            used={of.calls_today}
            most={of.calls_a_day}
            per={google ? "since midnight in California" : "in the last 24 hours"}
          />
        )}
        {of.calls_a_minute !== null && (
          <Limit
            label={`Calls in the busiest minute of ${of.model}`}
            used={of.most_calls}
            most={of.calls_a_minute}
            per="in the busiest minute"
          />
        )}
        {of.calls_a_day === null && of.calls_a_minute === null && "Not entered"}
      </td>
      <td>
        {of.tokens_a_minute === null ? (
          "Not entered"
        ) : (
          <Limit
            label={`Tokens in the busiest minute of ${of.model}`}
            used={of.most_limited_tokens}
            most={of.tokens_a_minute}
            per={google ? "input in the busiest minute" : "in the busiest minute"}
          />
        )}
      </td>
      <td>
        Our count
        <div className="row">
          <button type="button" className="quiet" onClick={() => enter(name)}>
            Change <span className="hidden">the limits of {name}</span>
          </button>
          <Ask
            label="Remove"
            about={`the limits of ${name}`}
            question={`Remove the limits that you entered for ${name}?`}
            yes="Remove the limits"
            change={async () => {
              await send(`/own-limits/${of.own_limits}/remove`);
              await reload();
            }}
          />
        </div>
      </td>
    </>
  );
}

function Enter(props: {
  model: string;
  setModel: (model: string) => void;
  field: RefObject<HTMLInputElement | null>;
  reload: () => Promise<void>;
}) {
  const { model, setModel, field, reload } = props;
  const models = useLoad<Model[]>("/models");
  const [callsAMinute, setCallsAMinute] = useState("");
  const [tokensAMinute, setTokensAMinute] = useState("");
  const [callsADay, setCallsADay] = useState("");
  const { busy, problem, run } = useChange();
  const numbers = [callsAMinute, tokensAMinute, callsADay];
  const ready = numbers.some((text) => text.trim()) && numbers.every((text) => !text.trim() || readCount(text));
  function submit(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await send("/own-limits", {
        model: model.trim(),
        calls_a_minute: readCount(callsAMinute) ?? null,
        tokens_a_minute: readCount(tokensAMinute) ?? null,
        calls_a_day: readCount(callsADay) ?? null,
      });
      for (const empty of [setModel, setCallsAMinute, setTokensAMinute, setCallsADay]) empty("");
      await reload();
    });
  }
  const number = (label: string, help: string, value: string, change: (value: string) => void) => (
    <Field
      label={label}
      help={help}
      problem={value.trim() && !readCount(value) ? "Write a whole number, such as 20 or 250K." : undefined}
    >
      {(about) => (
        <input
          {...about}
          inputMode="decimal"
          autoComplete="off"
          value={value}
          onChange={(event) => change(event.target.value)}
        />
      )}
    </Field>
  );
  return (
    <section>
      <h2>Enter the limits of a model</h2>
      <p>
        For a provider that does not send them. For Gemini, open{" "}
        <a href="https://aistudio.google.com/rate-limit" target="_blank" rel="noreferrer">
          Rate Limit in AI Studio
        </a>
        , choose your project, and copy the number after the “/” from each column. They only show how close you
        are: the gateway stops no call because of them.
      </p>
      <form onSubmit={submit} aria-label="Enter the limits of a model">
        <datalist id="models-with-limits">
          {(models.data ?? []).map((each) => (
            <option key={`${each.provider}/${each.model}`} value={`${each.provider}/${each.model}`} />
          ))}
        </datalist>
        <Field label="Model">
          {(about) => (
            <input
              {...about}
              ref={field}
              list="models-with-limits"
              required
              autoComplete="off"
              spellCheck={false}
              placeholder="provider/model"
              value={model}
              onChange={(event) => setModel(event.target.value)}
            />
          )}
        </Field>
        {number("Calls a minute", "RPM in AI Studio. Leave a field empty if there is no limit.", callsAMinute, setCallsAMinute)}
        {number("Tokens a minute", "TPM in AI Studio.", tokensAMinute, setTokensAMinute)}
        {number("Calls a day", "RPD in AI Studio.", callsADay, setCallsADay)}
        {problem && <Notice kind="bad">{problem}</Notice>}
        <button className="primary" disabled={busy || !ready}>
          Save the limits
        </button>
      </form>
    </section>
  );
}

function Limit(props: { label: string; used: number | null; most: number | null; per: string }) {
  const { label, used, most, per } = props;
  if (most === null) return "Not told";
  return (
    <div className="limit">
      <span className="amounts">
        {used === null ? "Allowed: " : `${count(used)} of `}
        {count(most)}
      </span>
      {used !== null && <Meter label={label} most={most} used={used} />}
      <span className="help">{per}</span>
    </div>
  );
}
