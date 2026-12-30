import { useState } from "react";
import { type Series, ticks } from "../chart";
import { Table, count } from "../parts";

/** One bar for each step of time, made of its series. The table below it has the same numbers. */
export function BarChart(props: {
  title: string;
  first: string; // the title of the first column
  steps: string[];
  series: Series[];
  write: (value: number) => string;
  short?: (value: number) => string; // for the axis
  limit?: number | null | undefined; // for the time of one bar
  empty?: string;
}) {
  const { title, steps, series, write, limit } = props;
  const [at, setAt] = useState<number>();
  const sums = steps.map((_, index) => series.reduce((sum, each) => sum + (each.values[index] ?? 0), 0));
  const axis = ticks(Math.max(...sums, limit ?? 0));
  const top = axis.at(-1) ?? 1;
  const percent = (value: number) => `${(value / top) * 100}%`;
  return (
    <figure className="chart box">
      <figcaption>{title}</figcaption>
      {series.length === 0 ? (
        <p className="empty">{props.empty}</p>
      ) : (
        <>
          {(series.length > 1 || series[0]?.name !== title || limit) && (
            <ul className="legend">
              {series.map((each) => (
                <li key={each.name}>
                  <Swatch colour={each.colour} />
                  {each.name}
                </li>
              ))}
              {limit && (
                <li>
                  <i className="dash" />
                  Limit of the provider: {count(limit)}
                </li>
              )}
            </ul>
          )}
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
              {limit && <div className="most" style={{ bottom: percent(limit) }} />}
              {steps.map((each, index) => (
                <div key={index} className="slot" onPointerEnter={() => setAt(index)}>
                  <div className="stack" style={{ height: percent(sums[index] ?? 0) }}>
                    {series.map(
                      ({ name, colour, values }) =>
                        !!values[index] && (
                          <div key={name} style={{ flexGrow: values[index], background: colour }} />
                        ),
                    )}
                  </div>
                  {at === index && (
                    <div className={`hint ${index < steps.length / 2 ? "" : "left"}`}>
                      <strong>{each}</strong>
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
              <span>{steps[0]}</span>
              {steps.length > 1 && <span>{steps.at(-1)}</span>}
            </div>
          </div>
          <details>
            <summary>Show as a table</summary>
            <Table label={title}>
              <thead>
                <tr>
                  <th>{props.first}</th>
                  {series.map((each) => (
                    <th key={each.name} className="number">
                      {each.name}
                    </th>
                  ))}
                  <th className="number">All</th>
                </tr>
              </thead>
              <tbody>
                {steps.map((each, index) => (
                  <tr key={index}>
                    <th scope="row">{each}</th>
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
