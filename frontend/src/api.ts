/** The control API: its answers, one way to ask, and one way to load. */

import { useCallback, useEffect, useState } from "react";

export interface Me {
  workspace: string;
  login: string;
  name: string | null;
  email: string | null;
  photo: string;
  gateway_url: string;
  providers: { id: string; name: string; company: string }[];
}

export interface ProviderKey {
  id: string;
  provider: string;
  last_four: string;
  removed: boolean;
  free: boolean;
  cap_nanos: number | null;
  spent_nanos: number;
  reserved_nanos: number;
  notice: string | null;
}

/** The provider's own numbers with its last answer, our count, and what the user entered. */
export interface ModelLimits {
  provider: string;
  model: string;
  most_calls: number;
  most_tokens: number;
  at: string | null;
  requests_left: number | null;
  requests_limit: number | null;
  requests_window: "minute" | "day" | null;
  tokens_left: number | null;
  tokens_limit: number | null;
  tokens_window: "minute" | "day" | null;
  calls_today: number;
  most_limited_tokens: number;
  own_limits: string | null;
  calls_a_minute: number | null;
  tokens_a_minute: number | null;
  calls_a_day: number | null;
}

export interface GatewayKey {
  id: string;
  name: string;
  created_at: string;
  cancelled_at: string | null;
}

export interface Model {
  provider: string;
  model: string;
  prices: { above_tokens: number; input_nanos_per_million: number; output_nanos_per_million: number }[];
  source: string | null;
  own_price: string | null;
}

export interface Fallback {
  id: string;
  model: string;
  backup: string;
}

export interface Entry {
  at: string;
  action: string;
  subject: string;
}

interface Sums {
  calls: number;
  errors: number;
  cost_nanos: number;
  input_tokens: number;
  output_tokens: number;
}

export interface LoggedCall {
  id: string;
  at: string;
  app: string | null;
  provider: string | null;
  model: string | null;
  status: number | null;
  failed: boolean;
  delay_ms: number | null;
  total_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_nanos: number | null;
  backup: boolean;
}

export interface Usage {
  first: string;
  last: string;
  since: string | null;
  total: Sums & {
    running: number;
    median_ms: number | null;
    p95_ms: number | null;
  };
  days: (Sums & { day: string })[];
  model_days: (Sums & { day: string; provider: string | null; model: string | null })[];
  apps: (Sums & { id: string | null; name: string | null; cancelled: boolean })[];
  models: (Sums & { provider: string | null; model: string | null; median_ms: number | null })[];
  statuses: { status: number | null; calls: number }[];
}

/** Short steps of time. The last one is still running. */
export interface Metrics {
  step_seconds: number;
  steps: string[];
  statuses: { at: string; status: number | null; running: boolean; calls: number }[];
  models: {
    at: string;
    provider: string;
    model: string;
    calls: number;
    input_tokens: number;
    output_tokens: number;
  }[];
}

export class Problem extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** Whoever shows the page hears of a login that has ended, wherever it is noticed. */
const signedOut = new EventTarget();
export function onSignedOut(listener: () => void): () => void {
  signedOut.addEventListener("now", listener);
  return () => signedOut.removeEventListener("now", listener);
}

async function ask<T>(path: string, request: RequestInit): Promise<T> {
  let answer: Response;
  try {
    answer = await fetch(path, request);
  } catch (problem) {
    if (request.signal?.aborted) throw problem;
    throw new Problem(0, "The gateway cannot be reached. Check your connection and try again.");
  }
  if (answer.status === 401) signedOut.dispatchEvent(new Event("now"));
  if (answer.status === 204) return undefined as T;
  const body: unknown = await answer.json().catch(() => undefined);
  if (answer.ok) return body as T;
  const detail = (body as { detail?: unknown } | undefined)?.detail;
  throw new Problem(
    answer.status,
    typeof detail === "string" ? detail : "Something went wrong. Please try again.",
  );
}

export function send<T = undefined>(path: string, body?: object): Promise<T> {
  const headers = { "Content-Type": "application/json" };
  return ask<T>(path, { method: "POST", headers, body: body && JSON.stringify(body) });
}

export interface Loaded<T> {
  data?: T;
  problem?: string;
  reload: () => Promise<void>;
}

async function read<T>(path: string, signal?: AbortSignal): Promise<{ data?: T; problem?: string }> {
  try {
    return { data: await ask<T>(path, { signal: signal ?? null }) };
  } catch (problem) {
    return { problem: words(problem) };
  }
}

/** While it loads again, the old answer stays on the screen. */
export function useLoad<T>(path: string): Loaded<T> {
  const [found, setFound] = useState<{ path: string; data?: T; problem?: string }>();
  useEffect(() => {
    const leaving = new AbortController();
    const { signal } = leaving;
    void read<T>(path, signal).then((answer) => signal.aborted || setFound({ path, ...answer }));
    return () => leaving.abort();
  }, [path]);
  const reload = useCallback(async () => setFound({ path, ...(await read<T>(path)) }), [path]);
  const current = found?.path === path ? found : undefined;
  return { data: current?.data, problem: current?.problem, reload };
}

export function words(problem: unknown): string {
  return problem instanceof Problem ? problem.message : "Something went wrong. Please try again.";
}
