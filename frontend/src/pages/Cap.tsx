import type { ProviderKey } from "../api";
import { Meter, Money, fullness } from "../parts";

/** How much of the cap is used. */
export function Cap({ keyInfo: key }: { keyInfo: ProviderKey }) {
  if (key.cap_nanos === null) return <p>Marked free, without a cap.</p>;
  return <Paid cap={key.cap_nanos} spent={key.spent_nanos} reserved={key.reserved_nanos} />;
}

function Paid({ cap, spent, reserved }: { cap: number; spent: number; reserved: number }) {
  const state = fullness(spent + reserved, cap);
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
      <Meter label="Used part of the cap" most={cap} used={spent} held={reserved} />
      {state === "near" && <p className="state near">Close to the cap</p>}
      {state === "full" && <p className="state full">Cap reached. Paid calls are refused.</p>}
    </>
  );
}
