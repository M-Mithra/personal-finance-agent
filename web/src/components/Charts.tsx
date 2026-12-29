import { useState, type ReactNode } from "react";
import { dayOfMonth, money } from "../format";
import type { Day } from "../types";

/** Horizontal magnitude bars; one series, value at the tip, details on hover/focus. */
export function HBars({ items, currency, label, format }: {
  items: { name: string; total: string; detail: string }[];
  currency: string | null;
  label: string;
  format?: (value: string) => string;
}) {
  const show = format ?? ((value: string) => money(value, currency));
  const [tip, setTip] = useState<{ index: number } | null>(null);
  const max = Math.max(...items.map((i) => Number(i.total)), 1);
  return (
    <div className="hbars" role="list" aria-label={label}>
      {items.map((item, index) => {
        const pct = (Number(item.total) / max) * 100;
        return (
          <div className="hbar" role="listitem" key={item.name} tabIndex={0}
            aria-label={`${item.name}: ${show(item.total)}, ${item.detail}`}
            onMouseEnter={() => setTip({ index })} onMouseLeave={() => setTip(null)}
            onFocus={() => setTip({ index })} onBlur={() => setTip(null)}>
            <span className="hbar-label" title={item.name}>{item.name}</span>
            <span className="hbar-value">{show(item.total)}</span>
            <span className="hbar-track"><span className="hbar-fill" style={{ width: `${pct}%` }} /></span>
            {tip?.index === index && (
              <div className="tooltip" style={{ left: "60%", top: 0 }}>
                <strong>{show(item.total)}</strong><span>{item.name} · {item.detail}</span>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

/** The month as a calendar. Every day is the same size; a deeper shade means more was spent.
 * Shades follow the order of the days, so one very large payment can't wash out the rest. */
export function MonthCalendar({ days, month, currency, open, onOpen, popup }: {
  days: Day[]; month: string; currency?: string | null; open: number | null; onOpen: (day: number | null) => void; popup?: ReactNode;
}) {
  const [picked, setPicked] = useState<number | null>(null);
  const most = days.reduce((a, b) => (Number(b.total) > Number(a.total) ? b : a), days[0]);
  if (!most || Number(most.total) === 0) return null;
  const shown = days.find((d) => d.day === (picked ?? open)) ?? most;
  const amounts = days.map((d) => Number(d.total)).filter((v) => v > 0);
  const shade = (total: number) => (total > 0 ? Math.ceil((amounts.filter((v) => v <= total).length / amounts.length) * 4) : 0);
  const [year, number] = month.split("-").map(Number);
  const offset = (new Date(year, number - 1, 1).getDay() + 6) % 7; // Monday first
  return (
    <figure className="calendar">
      <div className="calendar-grid" onPointerLeave={() => setPicked(null)}>
        {WEEKDAYS.map((name) => <span key={name} className="weekday" aria-hidden="true">{name}</span>)}
        {days.map((d) => (
          <button type="button" key={d.day} className={`day shade-${shade(Number(d.total))}${d.day === shown.day ? " on" : ""}`}
            style={d.day === 1 ? { gridColumnStart: offset + 1 } : undefined}
            disabled={!d.payments?.length} aria-expanded={d.payments?.length ? d.day === open : undefined}
            aria-label={`${dayOfMonth(month, d.day)}: ${Number(d.total) ? money(d.total, currency) : "nothing spent"}`}
            onPointerEnter={() => setPicked(d.day)} onFocus={() => setPicked(d.day)} onBlur={() => setPicked(null)}
            onClick={() => onOpen(d.day === open ? null : d.day)}>
            <i>{d.day}</i>
          </button>
        ))}
      </div>
      {popup}
      <figcaption className="calendar-read">
        <span>{picked === null && open === null ? `Biggest day, ${dayOfMonth(month, shown.day)}` : dayOfMonth(month, shown.day)}</span>
        <b>{Number(shown.total) ? money(shown.total, currency) : "Nothing spent"}</b>
        {shown.count > 1 && <span>{shown.count} payments</span>}
      </figcaption>
      <p className="calendar-key" aria-hidden="true">Less<i className="shade-1" /><i className="shade-2" /><i className="shade-3" /><i className="shade-4" />More</p>
    </figure>
  );
}
