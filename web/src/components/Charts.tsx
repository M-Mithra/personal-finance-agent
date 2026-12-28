import { useEffect, useRef, useState } from "react";
import { compactMoney, dayOfMonth, money, monthLabel, niceTicks, shortMonth } from "../format";

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

/** Column bar with a 4px rounded data end and a square baseline. */
function columnPath(x: number, y: number, w: number, h: number) {
  const r = Math.min(4, w / 2, h);
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}

interface Tip { x: number; y: number; title: string; value: string }

/** Spending per month: one series, the selected month in the accent, others muted. */
export function MonthlyColumns({ data, currency, selected, onSelect }: {
  data: { month: string; total: string }[];
  currency: string | null;
  selected: string;
  onSelect: (month: string) => void;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [tip, setTip] = useState<Tip | null>(null);
  const height = 190;
  const margin = { top: 22, right: 4, bottom: 26, left: 44 };
  const values = data.map((d) => Number(d.total));
  const ticks = niceTicks(Math.max(...values, 1));
  const top = ticks[ticks.length - 1];
  const plotW = Math.max(0, width - margin.left - margin.right);
  const plotH = height - margin.top - margin.bottom;
  const band = data.length ? plotW / data.length : 0;
  const barW = Math.min(24, band * 0.6);
  const y = (v: number) => margin.top + plotH - (v / top) * plotH;

  return (
    <div className="chart" ref={ref}>
      {width > 0 && (
        <svg width={width} height={height} role="img"
          aria-label={`Spending per month: ${data.map((d) => `${monthLabel(d.month)} ${money(d.total, currency)}`).join(", ")}`}>
          {ticks.map((t) => (
            <g key={t}>
              <line className="gridline" x1={margin.left} x2={width - margin.right} y1={y(t)} y2={y(t)} />
              <text className="tick" x={margin.left - 8} y={y(t)} dy="0.32em" textAnchor="end">{compactMoney(t, currency)}</text>
            </g>
          ))}
          <line className="baseline" x1={margin.left} x2={width - margin.right} y1={y(0)} y2={y(0)} />
          {data.map((d, i) => {
            const value = Number(d.total);
            const cx = margin.left + band * i + band / 2;
            const h = Math.max(0, y(0) - y(value));
            const isSelected = d.month === selected;
            const show = () => setTip({ x: cx, y: y(value), title: monthLabel(d.month, true), value: money(d.total, currency) });
            return (
              <g key={d.month}>
                <rect className="hit" x={cx - band / 2} y={margin.top} width={band} height={plotH + margin.bottom}
                  tabIndex={0} role="button" aria-label={`${monthLabel(d.month, true)}: ${money(d.total, currency)}. Show this month.`}
                  onMouseEnter={show} onFocus={show} onMouseLeave={() => setTip(null)} onBlur={() => setTip(null)}
                  onClick={() => onSelect(d.month)}
                  onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(d.month); } }} />
                <path className={`bar${isSelected ? " selected" : ""}`} d={columnPath(cx - barW / 2, y(value), barW, h)} pointerEvents="none" />
                {isSelected && (
                  <text className="cap-label" x={cx} y={y(value) - 7} textAnchor="middle">{compactMoney(value, currency)}</text>
                )}
                <text className="tick tick-x" x={cx} y={height - 8} textAnchor="middle">{shortMonth(d.month)}</text>
              </g>
            );
          })}
        </svg>
      )}
      {tip && (
        <div className="tooltip" style={{ left: tip.x, top: tip.y }}>
          <strong>{tip.value}</strong><span>{tip.title}</span>
        </div>
      )}
    </div>
  );
}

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
            <span className="hbar-track">
              <span className="hbar-fill" style={{ width: `calc((100% - 92px) * ${pct / 100})` }} />
              <span className="hbar-value">{show(item.total)}</span>
            </span>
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

/** A month of spending, one bar a day. Point at a day to read it; the biggest day is shown otherwise. */
export function DayBars({ days, month, currency }: {
  days: { day: number; total: string; count: number }[]; month: string; currency?: string | null;
}) {
  const [picked, setPicked] = useState<number | null>(null);
  const most = days.reduce((a, b) => (Number(b.total) > Number(a.total) ? b : a), days[0]);
  if (!most || Number(most.total) === 0) return null;
  const shown = days.find((d) => d.day === picked) ?? most;
  const pick = (event: React.PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const index = Math.floor(((event.clientX - box.left) / box.width) * days.length);
    setPicked(days[Math.min(Math.max(index, 0), days.length - 1)].day);
  };
  return (
    <figure className="days">
      <figcaption className="days-read">
        <span>{picked === null ? "Biggest day" : dayOfMonth(month, shown.day)}</span>
        <b>{picked === null && `${dayOfMonth(month, shown.day)}, `}{Number(shown.total) ? money(shown.total, currency) : "nothing spent"}</b>
        {shown.count > 1 && <span>in {shown.count} payments</span>}
      </figcaption>
      <div className="days-plot" aria-hidden="true" onPointerMove={pick} onPointerDown={pick} onPointerLeave={() => setPicked(null)}>
        {days.map((d) => (
          <span key={d.day} className={`day${d.day === shown.day ? " on" : ""}`}>
            <i style={{ height: Number(d.total) ? `${Math.max((Number(d.total) / Number(most.total)) * 100, 4)}%` : "2px", animationDelay: `${d.day * 9}ms` }} />
          </span>
        ))}
      </div>
      <div className="days-axis" aria-hidden="true"><span>1</span><span>{Math.ceil(days.length / 2)}</span><span>{days.length}</span></div>
      <table className="sr-only">
        <caption>Spending by day</caption>
        <tbody>{days.filter((d) => d.count > 0).map((d) => <tr key={d.day}><th scope="row">{dayOfMonth(month, d.day)}</th><td>{money(d.total, currency)}</td></tr>)}</tbody>
      </table>
    </figure>
  );
}
