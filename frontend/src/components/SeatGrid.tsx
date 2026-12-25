import { memo, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { bdt } from "../format";
import type { SectionInfo } from "../types";

export type SeatView = "free" | "selected" | "held" | "sold" | "yours";

export const SEAT_WORDS: Record<SeatView, string> = {
  free: "free",
  selected: "selected",
  held: "held by someone else",
  sold: "sold",
  yours: "held for you",
};

/** Every state has its own sign and its own shape, not only its own colour. */
export function SeatFace({ view, number }: { view: SeatView; number: number }) {
  const sign = { free: null, selected: "✓", held: "…", sold: "×", yours: "★" }[view];
  return (
    <>
      {sign && <b aria-hidden="true">{sign}</b>}
      {view !== "sold" && <span aria-hidden="true">{number}</span>}
    </>
  );
}

const Seat = memo(function Seat(props: {
  id: string;
  number: number;
  row: number;
  view: SeatView;
  about: string;
  reachable: boolean;
  onToggle: (id: string) => void;
}) {
  const { id, view } = props;
  const usable = view === "free" || view === "selected";
  return (
    <button
      type="button"
      className={`seat ${view}`}
      data-seat={id}
      data-row={props.row}
      data-number={props.number}
      tabIndex={props.reachable ? 0 : -1}
      aria-pressed={view === "selected"}
      aria-disabled={!usable}
      aria-label={`Seat ${id}, ${props.about}, ${SEAT_WORDS[view]}`}
      onClick={() => usable && props.onToggle(id)}
    >
      <SeatFace view={view} number={props.number} />
    </button>
  );
});

export function SeatGrid({
  section,
  viewOf,
  onToggle,
}: {
  section: SectionInfo;
  viewOf: (id: string) => SeatView;
  onToggle: (id: string) => void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  // One tab stop per section; the arrow keys move inside it.
  const [cursor, setCursor] = useState({ row: 0, number: 1 });

  useEffect(() => {
    const box = scroller.current;
    if (!box) return;
    // The middle of the row is where the good seats are, so start there.
    const centre = () => (box.scrollLeft = (box.scrollWidth - box.clientWidth) / 2);
    const observer = new ResizeObserver(centre);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);

  const move = (event: KeyboardEvent<HTMLDivElement>) => {
    const from = (event.target as HTMLElement).dataset;
    if (from.row === undefined) return;
    let row = Number(from.row);
    let number = Number(from.number);
    const seatsIn = (index: number) => section.rows[index]?.seats ?? 0;
    switch (event.key) {
      case "ArrowLeft":
        number -= 1;
        break;
      case "ArrowRight":
        number += 1;
        break;
      case "ArrowUp":
      case "ArrowDown": {
        const next = row + (event.key === "ArrowUp" ? -1 : 1);
        // Rows are centred, so keep the place in the hall and not the number.
        number = Math.round(number + (seatsIn(next) - seatsIn(row)) / 2);
        row = next;
        break;
      }
      case "Home":
        number = 1;
        break;
      case "End":
        number = seatsIn(row);
        break;
      default:
        return;
    }
    event.preventDefault();
    if (row < 0 || row >= section.rows.length) return;
    number = Math.min(Math.max(number, 1), seatsIn(row));
    setCursor({ row, number });
    scroller.current?.querySelector<HTMLElement>(`[data-row="${row}"][data-number="${number}"]`)?.focus();
  };

  return (
    <div className="grid-scroller" ref={scroller} onKeyDown={move}>
      <div className="grid" role="group" aria-label={`Seats in ${section.name}. Move with the arrow keys.`}>
        {section.rows.map((row, rowIndex) => (
          <div className="row" key={row.label}>
            <span className="row-label" aria-hidden="true">
              {row.label}
            </span>
            <div className="row-seats">
              {Array.from({ length: row.seats }, (_, index) => {
                const id = `${row.label}-${index + 1}`;
                return (
                  <Seat
                    key={id}
                    id={id}
                    number={index + 1}
                    row={rowIndex}
                    view={viewOf(id)}
                    about={`${section.name}, ${bdt(section.price)}`}
                    reachable={cursor.row === rowIndex && cursor.number === index + 1}
                    onToggle={onToggle}
                  />
                );
              })}
            </div>
            <span className="row-label end" aria-hidden="true">
              {row.label}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
