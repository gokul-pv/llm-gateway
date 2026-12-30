import { useState } from "react";
import { type Series, ticks } from "../chart";
import { Table, day } from "../parts";

/** One bar for each day, made of its series. The same numbers are in the table below it. */
export function DayChart(props: {
  title: string;
  days: string[];
  series: Series[];
  write: (value: number) => string;
  short?: (value: number) => string; // for the axis
  empty: string;
}) {
  const { title, days, series, write } = props;
  const [at, setAt] = useState<number>();
  const sums = days.map((_, index) => series.reduce((sum, each) => sum + (each.values[index] ?? 0), 0));
  const axis = ticks(Math.max(...sums, 0));
  const top = axis.at(-1) ?? 1;
  const percent = (value: number) => `${(value / top) * 100}%`;
  return (
    <figure className="chart box">
      <figcaption>{title}</figcaption>
      {series.length === 0 ? (
        <p className="empty">{props.empty}</p>
      ) : (
        <>
          <ul className="legend">
            {series.map((each) => (
              <li key={each.name}>
                <Swatch colour={each.colour} />
                {each.name}
              </li>
            ))}
          </ul>
          <div className="plot" aria-hidden="true">
            <div className="scale">
              {axis.map((value) => (
                <span key={value} style={{ bottom: percent(value) }}>
                  {(props.short ?? write)(value)}
                </span>
              ))}
            </div>
            <div className="bars" onPointerLeave={() => setAt(undefined)}>
              {axis.slice(1).map((value) => (
                <div key={value} className="line" style={{ bottom: percent(value) }} />
              ))}
              {days.map((each, index) => (
                <div key={each} className="slot" onPointerEnter={() => setAt(index)}>
                  <div className="stack" style={{ height: percent(sums[index] ?? 0) }}>
                    {series.map(
                      ({ name, colour, values }) =>
                        !!values[index] && (
                          <div key={name} style={{ flexGrow: values[index], background: colour }} />
                        ),
                    )}
                  </div>
                  {at === index && (
                    <div className={`hint ${index < days.length / 2 ? "" : "left"}`}>
                      <strong>{day(each)}</strong>
                      {series.map(
                        ({ name, colour, values }) =>
                          !!values[index] && (
                            <span key={name}>
                              <Swatch colour={colour} />
                              {name} <b>{write(values[index])}</b>
                            </span>
                          ),
                      )}
                      <span>
                        All <b>{write(sums[index] ?? 0)}</b>
                      </span>
                    </div>
                  )}
                </div>
              ))}
            </div>
            <div className="axis">
              <span>{day(days[0] ?? "")}</span>
              {days.length > 1 && <span>{day(days.at(-1) ?? "")}</span>}
            </div>
          </div>
          <details>
            <summary>Show as a table</summary>
            <Table label={title}>
              <thead>
                <tr>
                  <th>Day</th>
                  {series.map((each) => (
                    <th key={each.name} className="number">
                      {each.name}
                    </th>
                  ))}
                  <th className="number">All</th>
                </tr>
              </thead>
              <tbody>
                {days.map((each, index) => (
                  <tr key={each}>
                    <th scope="row">{day(each)}</th>
                    {series.map(({ name, values }) => (
                      <td key={name} className="number">
                        {write(values[index] ?? 0)}
                      </td>
                    ))}
                    <td className="number">{write(sums[index] ?? 0)}</td>
                  </tr>
                ))}
              </tbody>
            </Table>
          </details>
        </>
      )}
    </figure>
  );
}

const Swatch = ({ colour }: { colour: string }) => <i className="swatch" style={{ background: colour }} />;
