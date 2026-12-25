import { useState } from "react";
import { longDate, money, monthLabel, shortMonth } from "../format";
import type { Dataset, Overview as OverviewData } from "../types";
import { HBars, MonthlyColumns } from "./Charts";
import { Card, Icon, Segmented, TrustChip } from "./ui";

function ViewToggle({ table, onChange }: { table: boolean; onChange: (table: boolean) => void }) {
  return (
    <button type="button" className="button button-ghost view-toggle" onClick={() => onChange(!table)}
      aria-pressed={table} title={table ? "Show chart" : "Show as table"}>
      {table ? <Icon.Chart size={14} /> : <Icon.Table size={14} />}{table ? "Chart" : "Table"}
    </button>
  );
}

function Delta({ data }: { data: OverviewData }) {
  const c = data.comparison;
  if (!c) return <span className="kpi-foot">No earlier month in your data to compare with</span>;
  if (c.direction === "no_change") return <span className="kpi-foot">Same as {shortMonth(c.previous_month)}</span>;
  const up = c.direction === "increase";
  // Spending going up is the unfavourable direction.
  return (
    <span className="kpi-foot">
      <span className={`delta ${up ? "delta-bad" : "delta-good"}`}>
        {up ? <Icon.ArrowUp size={13} /> : <Icon.ArrowDown size={13} />}
        {money(c.absolute_difference.replace("-", ""), data.currency)}
        {c.percentage_difference && ` (${c.percentage_difference.replace("-", "")}%)`}
      </span>{" "}
      {up ? "more" : "less"} than {shortMonth(c.previous_month)}
    </span>
  );
}

export function Overview({ dataset, month, data, loading, onMonth }: {
  dataset: Dataset;
  month: string;
  data: OverviewData | null;
  loading: boolean;
  onMonth: (month: string) => void;
}) {
  const [monthTable, setMonthTable] = useState(false);
  const [categoryTable, setCategoryTable] = useState(false);
  const currency = data?.currency ?? dataset.currency;
  const top = data?.categories.items[0];
  const biggest = data?.largest.items[0];

  return (
    <section className="board" aria-label="Overview" aria-busy={loading}>
      <div className="board-head">
        <h1 className="board-title">{monthLabel(month, true)}</h1>
        <Segmented label="Month" value={month} onChange={onMonth}
          options={dataset.months.map((m) => ({ value: m, label: monthLabel(m) }))} />
      </div>

      <div className="kpis">
        <div className="card kpi kpi-hero">
          <div>
            <div className="kpi-label">Spent in {shortMonth(month)}{data && <TrustChip trust={data.summary.trust} />}</div>
            <div className="kpi-value">{data ? money(data.summary.total, currency) : <span className="skeleton" style={{ display: "block", height: 46, width: "70%" }} />}</div>
          </div>
          {data && <Delta data={data} />}
        </div>
        <div className="card kpi">
          <div className="kpi-label">Expenses</div>
          <div className="kpi-value num">{data?.summary.count ?? "—"}</div>
          <div className="kpi-foot">transactions</div>
        </div>
        <div className="card kpi">
          <div className="kpi-label">Income</div>
          <div className="kpi-value">{data ? money(data.income, currency) : "—"}</div>
          <div className="kpi-foot">received this month</div>
        </div>
        <div className="card kpi">
          <div className="kpi-label">Top category</div>
          <div className="kpi-value">{top?.name ?? "—"}</div>
          <div className="kpi-foot">{top ? `${top.share}% of spending` : "no categories"}</div>
        </div>
        <div className="card kpi">
          <div className="kpi-label">Largest expense</div>
          <div className="kpi-value">{biggest ? money(biggest.amount, currency) : "—"}</div>
          <div className="kpi-foot" title={biggest?.description}>{biggest ? biggest.merchant ?? biggest.description : " "}</div>
        </div>
      </div>

      <Card title="Spending by month" subtitle="Expenses only; transfers, refunds and income excluded. Select a month."
        action={<ViewToggle table={monthTable} onChange={setMonthTable} />}>
        {monthTable ? (
          <table className="table">
            <thead><tr><th>Month</th><th className="right">Spent</th></tr></thead>
            <tbody>{dataset.monthly_spending.map((m) => (
              <tr key={m.month}><td>{monthLabel(m.month, true)}</td><td className="right">{money(m.total, m.currency)}</td></tr>
            ))}</tbody>
          </table>
        ) : (
          <MonthlyColumns data={dataset.monthly_spending} currency={currency} selected={month} onSelect={onMonth} />
        )}
      </Card>

      <div className="grid-2">
        <Card title="Where it went" subtitle={data ? (data.categories.items.length ? `${data.categories.items.length} categories` : "by category") : " "}
          action={<span style={{ display: "flex", gap: 6, alignItems: "center" }}>
            {data && <TrustChip trust={data.categories.trust} />}<ViewToggle table={categoryTable} onChange={setCategoryTable} />
          </span>}>
          {!data ? <div className="skeleton" style={{ height: 180 }} /> : data.categories.items.length === 0 ? (
            <p className="muted" style={{ margin: 0, fontSize: 13 }}>
              This data has no categories. {dataset.kind === "statement"
                ? "Bank statements don't include them; "
                : ""}a CSV with a <span className="mono">category</span> column fills this in.
            </p>
          ) : categoryTable ? (
            <table className="table">
              <thead><tr><th>Category</th><th className="right">Share</th><th className="right">Spent</th></tr></thead>
              <tbody>{data.categories.items.map((c) => (
                <tr key={c.name}><td>{c.name}</td><td className="right">{c.share}%</td><td className="right">{money(c.total, currency)}</td></tr>
              ))}</tbody>
            </table>
          ) : (
            <HBars label="Spending by category" currency={currency}
              items={data.categories.items.map((c) => ({ name: c.name, total: c.total, detail: `${c.share}% · ${c.count} transaction${c.count === 1 ? "" : "s"}` }))} />
          )}
          {data && data.categories.items.length > 0 && Number(data.categories.uncategorized) > 0 && (
            <p className="card-sub" style={{ marginTop: 10 }}>{money(data.categories.uncategorized, currency)} has no category.</p>
          )}
        </Card>

        <Card title="Top merchants" action={data && <TrustChip trust={data.merchants.trust} />}>
          {!data ? <div className="skeleton" style={{ height: 180 }} /> : (
            <ol className="rank-list">
              {data.merchants.items.map((m, i) => (
                <li key={m.name}>
                  <span className="rank">{i + 1}</span>
                  <span className="rank-name" title={m.name}>{m.name}<span className="faint"> · {m.count}</span></span>
                  <span className="num">{money(m.total, currency)}</span>
                </li>
              ))}
            </ol>
          )}
        </Card>
      </div>

      <Card title="Largest expenses" action={data && <TrustChip trust={data.largest.trust} />}>
        {!data ? <div className="skeleton" style={{ height: 160 }} /> : (
          <table className="table">
            <thead><tr><th>Date</th><th>Description</th><th className="right">Amount</th></tr></thead>
            <tbody>{data.largest.items.map((e) => (
              <tr key={e.id}>
                <td className="muted" style={{ whiteSpace: "nowrap", paddingRight: 12 }}>{longDate(e.date)}</td>
                <td><span className="desc">{e.description}</span><span className="sub">{[e.merchant !== e.description ? e.merchant : null, e.category].filter(Boolean).join(" · ")}</span></td>
                <td className="right">{money(e.amount, currency)}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      {data?.mixed_currencies && (
        <p className="card-sub">Your data has more than one currency; this view shows {currency} only. Totals are never added across currencies.</p>
      )}
    </section>
  );
}
