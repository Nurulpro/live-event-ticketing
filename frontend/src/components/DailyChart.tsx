import { useState } from "react";
import { bdt, count } from "../format";

export type Day = { day: string; revenue: number; bookings: number };

const dayName = (day: string) =>
  new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(day));

/** A round number just above the largest value, so that the axis reads well. */
function ceiling(value: number): number {
  if (value <= 0) return 100;
  const power = 10 ** Math.floor(Math.log10(value));
  return ([1, 2, 2.5, 5, 10].find((step) => step * power >= value) ?? 10) * power;
}

export function DailyChart({ days }: { days: Day[] }) {
  const [hovered, setHovered] = useState<number | null>(null);
  const top = ceiling(Math.max(...days.map((day) => day.revenue)));
  const every = Math.ceil(days.length / 6);
  const active = hovered === null ? undefined : days[hovered];

  return (
    <figure className="chart">
      <p className="chart-tip" aria-hidden="true">
        {active ? (
          <>
            <strong>{bdt(active.revenue)}</strong> on {dayName(active.day)}, {count(active.bookings)}{" "}
            {active.bookings === 1 ? "booking" : "bookings"}
          </>
        ) : (
          "Point at a day to see its numbers"
        )}
      </p>
      <div className="plot" onPointerLeave={() => setHovered(null)}>
        {[1, 0.5, 0].map((part) => (
          <div key={part} className="gridline" style={{ bottom: `${part * 100}%` }}>
            <span>{count((top * part) / 100)}</span>
          </div>
        ))}
        <div className="bars" aria-hidden="true">
          {days.map((day, index) => (
            <div
              key={day.day}
              className={`slot ${hovered === index ? "on" : ""}`}
              onPointerEnter={() => setHovered(index)}
              onPointerDown={() => setHovered(index)}
            >
              <i style={{ height: `${(day.revenue / top) * 100}%` }} />
            </div>
          ))}
        </div>
      </div>
      <div className="x-axis" aria-hidden="true">
        {days.map((day, index) => (
          <span key={day.day}>{index % every === 0 && <em>{dayName(day.day)}</em>}</span>
        ))}
      </div>
      <details>
        <summary>Show the numbers as a table</summary>
        <div className="table-scroll" tabIndex={0} role="region" aria-label="Sales per day">
          <table>
            <thead>
              <tr>
                <th>Business day</th>
                <th className="num">Revenue (BDT)</th>
                <th className="num">Bookings</th>
              </tr>
            </thead>
            <tbody>
              {days.map((day) => (
                <tr key={day.day}>
                  <td>{day.day}</td>
                  <td className="num">{count(day.revenue / 100)}</td>
                  <td className="num">{count(day.bookings)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
