import { useState } from "react";
import { isBankReference, longDate, money, monthLabel, monthName } from "../format";
import type { Dataset, Overview as OverviewData, Trust } from "../types";
import { DayBars, HBars, MonthlyColumns } from "./Charts";
import { Card, Icon, Segmented, TrustChip } from "./ui";

function ViewToggle({ table, onChange }: { table: boolean; onChange: (table: boolean) => void }) {
  return (
    <button type="button" className="button button-ghost view-toggle" onClick={() => onChange(!table)}
      aria-pressed={table} title={table ? "Show chart" : "Show as table"}>
      {table ? <Icon.Chart size={14} /> : <Icon.Table size={14} />}{table ? "Chart" : "Table"}
    </button>
  );
}

/** The month in one or two sentences, built only from verified figures. */
function Story({ data }: { data: OverviewData }) {
  const c = data.comparison;
  const top = data.categories.items[0];
  const shop = data.merchants.items[0];
  const share = Math.round(Number(top?.share ?? 0));
  return (
    <p className="story">
      {!c ? null : c.direction === "no_change" ? <>The same as {monthName(c.previous_month)}. </> : (
        <><b>{money(c.absolute_difference.replace("-", ""), data.currency)} {c.direction === "increase" ? "more" : "less"}</b> than {monthName(c.previous_month)}. </>
      )}
      {top && share >= 25 ? <>{share >= 50 ? "Most of it" : `${share}% of it`} went on <b>{top.name}</b>.</>
        : shop ? <>You spent the most at <b>{shop.name}</b>.</> : null}
    </p>
  );
}

function Hero({ data, month, loading }: { data: OverviewData | null; month: string; loading: boolean }) {
  const moved = data?.transfers;
  const biggest = data?.largest.items[0];
  return (
    <section className="hero kpi-hero" aria-busy={loading}>
      <div className="hero-top">
        <div className="hero-words">
          <div className="hero-label">You spent in {monthName(month)}</div>
          <div className="kpi-value">{data ? money(data.summary.total, data.currency) : <span className="skeleton hero-skeleton" />}</div>
          {data && <Story data={data} />}
        </div>
        {data?.days && <DayBars key={month} days={data.days} month={month} currency={data.currency} />}
      </div>
      {data && (
        <dl className="hero-facts">
          <div><dt>Money in</dt><dd>{money(data.income, data.currency)}</dd></div>
          <div><dt>Payments</dt><dd>{data.summary.count}</dd></div>
          {biggest && <div><dt>Biggest payment</dt><dd>{money(biggest.amount, data.currency)}<span>{biggest.merchant ?? biggest.description}</span></dd></div>}
          {moved && moved.count > 0 && (
            <div><dt>Moved to your own accounts</dt><dd>{money(moved.total, data.currency)}<span>not counted as spending</span></dd></div>
          )}
        </dl>
      )}
    </section>
  );
}

/** One line for the whole page; a card speaks up only if its own check did not pass. */
function Checked({ data }: { data: OverviewData }) {
  const all = [data.summary, data.categories, data.merchants, data.largest].every((part) => part.trust === "verified")
    && (!data.comparison || data.comparison.trust === "verified");
  if (!all) return null;
  return <p className="checked-line"><Icon.Check size={14} strokeWidth={2.6} />Every spending total here was calculated twice, in two different ways, and matched.</p>;
}

function Doubt({ trust }: { trust?: Trust }) {
  return trust && trust !== "verified" ? <TrustChip trust={trust} /> : null;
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

  return (
    <section className="board" aria-label="Overview" aria-busy={loading}>
      <div className="board-head">
        <h1 className="board-title">{monthLabel(month, true)}</h1>
        {dataset.months.length > 1 && <Segmented label="Month" value={month} onChange={onMonth}
          options={dataset.months.map((m) => ({ value: m, label: monthLabel(m) }))} />}
      </div>

      <Hero data={data} month={month} loading={loading} />
      {data && data.summary.trust !== "verified" && <TrustChip trust={data.summary.trust} />}

      <div className="grid-2">
        <Card title="Where it went" subtitle={data ? (data.categories.items.length ? `${data.categories.items.length} categories` : "by category") : " "}
          action={<span style={{ display: "flex", gap: 6, alignItems: "center" }}>
            <Doubt trust={data?.categories.trust} /><ViewToggle table={categoryTable} onChange={setCategoryTable} />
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

        <Card title="Who you paid" action={<Doubt trust={data?.merchants.trust} />}>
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

      {dataset.monthly_spending.length > 1 && (
      <Card title="Spending by month" subtitle="Choose a month to open it"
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
      )}

      <Card title="Biggest payments" action={<Doubt trust={data?.largest.trust} />}>
        {!data ? <div className="skeleton" style={{ height: 160 }} /> : (
          <table className="table">
            <thead><tr><th>Date</th><th>Paid to</th><th className="right">Amount</th></tr></thead>
            <tbody>{data.largest.items.map((e) => (
              <tr key={e.id}>
                <td className="muted" style={{ whiteSpace: "nowrap", paddingRight: 12 }}>{longDate(e.date)}</td>
                <td title={e.description}><span className="desc">{e.merchant ?? e.description}</span><span className="sub">{[e.category, e.merchant && e.merchant !== e.description && !isBankReference(e.description) ? e.description : null].filter(Boolean).join(" · ")}</span></td>
                <td className="right">{money(e.amount, currency)}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Card>
      {data && <Checked data={data} />}
      {data?.mixed_currencies && (
        <p className="card-sub">Your data has more than one currency; this view shows {currency} only. Totals are never added across currencies.</p>
      )}
    </section>
  );
}
