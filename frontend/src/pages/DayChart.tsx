import { useState } from "react";
import type { Usage } from "../api";
import { dollars } from "../money";
import { Money, Table, count, day, plural } from "../parts";

const HEIGHT = 140;

/** The cost of each day. The same numbers are in the table below it. */
export function DayChart({ days }: { days: Usage["days"] }) {
  const [at, setAt] = useState<number>();
  const most = Math.max(...days.map((each) => each.cost_nanos));
  const slot = 100 / days.length;
  const shown = at === undefined ? undefined : days[at];
  return (
    <figure className="chart box">
      <figcaption>
        Cost for each day (UTC)
        <span className="now">
          {shown
            ? `${day(shown.day)}: ${dollars(shown.cost_nanos)}, ${plural(shown.calls, "call")}`
            : most > 0
              ? `Highest: ${dollars(most)}`
              : "No cost in this period"}
        </span>
      </figcaption>
      {most > 0 && (
        <>
          <div className="bars" aria-hidden="true" onPointerLeave={() => setAt(undefined)}>
            {days.map((each, index) => (
              <div
                key={each.day}
                className="slot"
                style={{ width: `${slot}%`, height: HEIGHT }}
                onPointerEnter={() => setAt(index)}
              >
                <div
                  className="bar"
                  style={{
                    // A day with a small cost still shows a line.
                    height: each.cost_nanos ? Math.max(2, (each.cost_nanos / most) * HEIGHT) : 0,
                  }}
                />
              </div>
            ))}
          </div>
          <div className="axis" aria-hidden="true">
            <span>{day(days[0]?.day ?? "")}</span>
            <span>{day(days.at(-1)?.day ?? "")}</span>
          </div>
        </>
      )}
      <details>
        <summary>Show as a table</summary>
        <Table label="Cost for each day">
          <thead>
            <tr>
              <th>Day</th>
              <th className="number">Calls</th>
              <th className="number">Errors</th>
              <th className="number">Cost</th>
            </tr>
          </thead>
          <tbody>
            {days.map((each) => (
              <tr key={each.day}>
                <th scope="row">{day(each.day)}</th>
                <td className="number">{count(each.calls)}</td>
                <td className="number">{count(each.errors)}</td>
                <td className="number">
                  <Money nanos={each.cost_nanos} />
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      </details>
    </figure>
  );
}
