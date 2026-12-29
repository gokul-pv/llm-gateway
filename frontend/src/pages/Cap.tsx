import type { ProviderKey } from "../api";
import { Money, count, time } from "../parts";

/** How much of the cap is used, or what the provider said about its own limits. */
export function Cap({ keyInfo: key }: { keyInfo: ProviderKey }) {
  return (
    <>
      {key.cap_nanos === null ? (
        <p>Marked free, without a cap.</p>
      ) : (
        <Meter cap={key.cap_nanos} spent={key.spent_nanos} reserved={key.reserved_nanos} />
      )}
      {key.provider === "gemini" ? (
        <p className="help">
          Rate limits: Google shows them only{" "}
          <a href="https://aistudio.google.com/rate-limit" target="_blank" rel="noreferrer">
            in AI Studio
          </a>
        </p>
      ) : (
        <Limits limits={key.provider_limits} />
      )}
    </>
  );
}

function Meter({ cap, spent, reserved }: { cap: number; spent: number; reserved: number }) {
  const used = spent + reserved;
  const share = (part: number) => Math.min(100, (part / cap) * 100);
  const state = used >= cap ? "full" : used >= cap * 0.8 ? "near" : "fine";
  return (
    <>
      <p className="amounts">
        <strong>
          <Money nanos={spent} />
        </strong>{" "}
        of <Money nanos={cap} />
        {reserved > 0 && (
          <>
            , and <Money nanos={reserved} /> held for running calls
          </>
        )}
      </p>
      <div
        className={`meter ${state}`}
        role="meter"
        aria-label="Used part of the cap"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(share(used))}
      >
        <span style={{ width: `${share(spent)}%` }} />
        <span className="held" style={{ width: `${Math.min(share(reserved), 100 - share(spent))}%` }} />
      </div>
      {state === "near" && <p className="state near">Close to the cap</p>}
      {state === "full" && <p className="state full">Cap reached. Paid calls are refused.</p>}
    </>
  );
}

function Limits({ limits }: { limits: ProviderKey["provider_limits"] }) {
  if (!limits) return <p className="help">Rate limits: not known yet</p>;
  const parts = [
    ["requests", limits.requests_left, limits.requests_limit] as const,
    ["tokens", limits.tokens_left, limits.tokens_limit] as const,
  ].filter(([, , most]) => most !== null);
  return (
    <p className="help">
      Rate limits{limits.model && ` of ${limits.model}`}:{" "}
      {parts
        .map(([what, left, most]) =>
          left === null ? `${count(most ?? 0)} ${what}` : `${count(left)} of ${count(most ?? 0)} ${what} left`,
        )
        .join(", ")}
      . As the provider said on {time(limits.at)}.
    </p>
  );
}
