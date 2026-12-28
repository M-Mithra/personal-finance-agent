import { useState, type ReactNode } from "react";
import { daysLabel, longDate, percent, taxMoney, titleCase } from "../format";
import type { TaxFlag, TaxLine, TaxReport, TaxResult, TaxSuggestion } from "../types";
import { HBars } from "./Charts";
import { Card, Icon, TrustChip } from "./ui";

const LESS = new Set(["deduction", "exempt", "relief", "credit", "payment"]);

const SEVERITY: Record<string, { label: string; tone: string }> = {
  critical: { label: "Critical", tone: "chip-bad" },
  high: { label: "High", tone: "chip-warn" },
  medium: { label: "Medium", tone: "chip-neutral" },
  info: { label: "Info", tone: "chip-accent" },
};

const RECON: Record<string, { label: string; tone: string }> = {
  match: { label: "Matches", tone: "chip-good" },
  under_declared: { label: "Under-declared", tone: "chip-bad" },
  over_declared: { label: "Over-declared", tone: "chip-warn" },
  not_in_statement: { label: "Not in statement", tone: "chip-neutral" },
  unclaimed_credit: { label: "Credit not claimed", tone: "chip-warn" },
  excess_credit: { label: "Credit over-claimed", tone: "chip-bad" },
  info: { label: "Info", tone: "chip-neutral" },
};

function download(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Chip({ tone, children, title }: { tone: string; children: ReactNode; title?: string }) {
  return <span className={`chip ${tone}`} title={title}>{children}</span>;
}

function SourceTag({ line }: { line: TaxLine }) {
  const source = line.evidence?.source ?? "derived";
  const ids = line.evidence?.transaction_ids ?? [];
  const title = [line.evidence?.note, ids.length ? `Transactions: ${ids.join(", ")}` : ""].filter(Boolean).join("\n");
  return <span className={`source source-${source}`} title={title || undefined}>{source}{ids.length ? ` · ${ids.length}` : ""}</span>;
}

function ComputationSheet({ report }: { report: TaxReport }) {
  const c = report.computation;
  const currency = c.currency;
  const [slabs, setSlabs] = useState(false);
  return (
    <Card title={`Computation · ${c.regime_label}`}
      subtitle="Every line with its section and where the figure came from. Hover a source for the transactions."
      action={<TrustChip trust={report.verification.trust} />}>
      <table className="table tax-sheet">
        <thead><tr><th>Item</th><th>Section</th><th>Source</th><th className="right">Amount</th></tr></thead>
        <tbody>
          {c.lines.map((line, index) => {
            const less = LESS.has(line.kind);
            const strong = line.kind === "subtotal" || line.kind === "total";
            return (
              <tr key={`${line.key}-${index}`} className={`kind-${line.kind}`}>
                <td>
                  <span className="desc">{less && <span className="faint">Less: </span>}{line.label}</span>
                  {line.note && <span className="sub">{line.note}</span>}
                </td>
                <td className="muted mono">{line.section ?? ""}</td>
                <td><SourceTag line={line} /></td>
                <td className={`right${strong ? " strong" : ""}`}>
                  {line.kind === "memo" ? <span className="faint">{taxMoney(line.amount, currency)}</span>
                    : less ? `(${taxMoney(line.amount, currency, { abs: true })})` : taxMoney(line.amount, currency)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="card-sub" style={{ marginTop: 10 }}>
        Effective rate {percent(c.effective_rate)} of gross income · marginal rate {percent(c.marginal_rate)}.
        {c.slab_breakdown.length > 0 && (
          <> <button type="button" className="link-button" onClick={() => setSlabs(!slabs)} aria-expanded={slabs}>
            {slabs ? "Hide" : "Show"} slab-by-slab</button></>
        )}
      </p>
      {slabs && (
        <table className="table" style={{ marginTop: 8 }}>
          <thead><tr><th>Band</th><th className="right">Rate</th><th className="right">Taxed here</th><th className="right">Tax</th></tr></thead>
          <tbody>{c.slab_breakdown.map((s) => (
            <tr key={s.lower}>
              <td>{taxMoney(s.lower, currency)} – {s.upper ? taxMoney(s.upper, currency) : "and above"}</td>
              <td className="right">{percent(s.rate)}</td>
              <td className="right">{taxMoney(s.taxable, currency)}</td>
              <td className="right">{taxMoney(s.tax, currency)}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
      <div className="work-section" style={{ marginTop: 14 }}>
        <h4 className="mini-head">Independent checks</h4>
        <ul className="check-list">
          {report.verification.checks.map((check) => (
            <li key={check.name}>
              <span style={{ color: check.ok ? "var(--good-ink)" : "var(--bad-ink)" }}>{check.ok ? <Icon.Check size={14} /> : <Icon.X size={14} />}</span>
              <span><b>{titleCase(check.name)}</b> <span className="muted">{check.detail}</span></span>
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}

function FlagItem({ flag, currency }: { flag: TaxFlag; currency: string }) {
  const meta = SEVERITY[flag.severity] ?? SEVERITY.info;
  return (
    <li className={`flag flag-${flag.severity}`}>
      <div className="flag-head">
        <Chip tone={meta.tone}>{flag.severity === "critical" || flag.severity === "high" ? <Icon.Alert size={12} /> : <Icon.Help size={12} />}{meta.label}</Chip>
        <strong>{flag.title}</strong>
        {flag.amount && <span className="num muted flag-amount">{taxMoney(flag.amount, currency)}</span>}
      </div>
      <p>{flag.detail}</p>
      <p><b>Do:</b> {flag.action}</p>
      <p className="faint mono">{flag.rule}{flag.transaction_ids.length ? ` · ${flag.transaction_ids.length} transaction${flag.transaction_ids.length === 1 ? "" : "s"}: ${flag.transaction_ids.slice(0, 4).join(", ")}${flag.transaction_ids.length > 4 ? "…" : ""}` : ""}</p>
    </li>
  );
}

function SuggestionItem({ s, currency, missed }: { s: TaxSuggestion; currency: string; missed?: boolean }) {
  return (
    <li className={`plan-item${missed ? " missed" : ""}`}>
      <div className="plan-head">
        <strong>{s.title}</strong>
        <span className="plan-saving num">{missed ? "would have saved " : "saves "}{taxMoney(s.saving, currency)}</span>
      </div>
      <p>{s.action}</p>
      <p className="faint">
        {s.conditions}
        {s.deadline && <> · {missed ? "deadline was" : "act by"} {longDate(s.deadline)}</>}
        {s.return_pct && <> · {s.return_pct}% of the amount comes back as tax saved</>}
      </p>
    </li>
  );
}

export function TaxBoard({ result }: { result: TaxResult }) {
  const r = result.report;
  const c = r.computation;
  const currency = c.currency;
  const [positionsTable, setPositionsTable] = useState(false);
  const balance = Number(c.balance_due);
  const urgent = r.deadlines.filter((d) => d.status === "due_soon" && d.kind === "filing");
  const positions = Object.entries(r.comparison.positions);
  const recommended = r.comparison.positions[r.comparison.recommended];
  const serious = r.flags.filter((f) => f.severity === "critical" || f.severity === "high");
  const fileName = `tax-workpaper-${r.pack.id}`;

  return (
    <section className="board" aria-label="Tax review">
      <div className="board-head">
        <div style={{ minWidth: 0 }}>
          <h1 className="board-title">{r.pack.country} · {r.pack.label}</h1>
          <p className="card-sub">Rule pack {r.pack.id} · {r.pack.law} · figures checked {longDate(r.pack.verified_on)} · as of {longDate(r.today)}</p>
        </div>
        <div className="row-actions">
          <button type="button" className="button" onClick={() => download(`${fileName}.md`, result.markdown, "text/markdown")}>
            <Icon.File size={14} />Workpaper
          </button>
          <button type="button" className="button button-ghost" onClick={() => download(`${fileName}.json`, JSON.stringify(r, null, 2), "application/json")}>
            JSON
          </button>
        </div>
      </div>

      {urgent.length > 0 && (
        <div className="alert alert-warn" role="status">
          <div className="alert-title"><Icon.Alert size={15} />Due {daysLabel(urgent[0].days_left)}: {longDate(urgent[0].date)}</div>
          {urgent.map((d) => <p key={d.key}>{d.label}{d.date !== urgent[0].date ? ` (${longDate(d.date)})` : ""}{d.note ? `. ${d.note}` : ""}</p>)}
        </div>
      )}

      <div className="kpis">
        <div className="card kpi kpi-hero">
          <div>
            <div className="kpi-label">Total tax · {c.regime_label}<TrustChip trust={r.verification.trust} /></div>
            <div className="kpi-value">{taxMoney(c.total_tax, currency)}</div>
          </div>
          <span className="kpi-foot">
            {percent(c.effective_rate)} of gross income {taxMoney(c.gross_income, currency)}; next {currency === "INR" ? "rupee" : "unit"} taxed at {percent(c.marginal_rate)}
          </span>
        </div>
        <div className="card kpi">
          <div className="kpi-label">{balance < 0 ? "Refund due" : balance > 0 ? "Still to pay" : "Balance"}</div>
          <div className={`kpi-value ${balance < 0 ? "tone-good" : balance > 0 ? "tone-bad" : ""}`}>{taxMoney(c.balance_due, currency, { abs: true })}</div>
          <div className="kpi-foot">after {taxMoney(c.taxes_paid, currency)} already paid</div>
        </div>
        <div className="card kpi">
          <div className="kpi-label">Taxable income</div>
          <div className="kpi-value">{taxMoney(c.taxable_income, currency)}</div>
          <div className="kpi-foot">after {taxMoney(c.total_deductions, currency)} of deductions</div>
        </div>
        <div className="card kpi">
          <div className="kpi-label">Best position</div>
          <div className="kpi-value">{recommended ? recommended.regime_label.replace(/ \(.*\)$/, "") : "—"}</div>
          <div className="kpi-foot">{positions.length > 1 ? `saves ${taxMoney(r.comparison.saving, currency)} vs the next best` : "only one position applies"}</div>
        </div>
        <div className="card kpi">
          <div className="kpi-label">Points to resolve</div>
          <div className={`kpi-value ${serious.length ? "tone-bad" : ""}`}>{serious.length}</div>
          <div className="kpi-foot">{r.flags.filter((f) => f.severity === "critical").length} critical before filing</div>
        </div>
      </div>

      <div className="grid-2">
        <Card title="Filing positions" subtitle="Total tax under each option the law allows; each one verified."
          action={positions.length > 1 && (
            <button type="button" className="button button-ghost view-toggle" onClick={() => setPositionsTable(!positionsTable)} aria-pressed={positionsTable}>
              {positionsTable ? <Icon.Chart size={14} /> : <Icon.Table size={14} />}{positionsTable ? "Chart" : "Table"}
            </button>
          )}>
          {positionsTable || positions.length < 2 ? (
            <table className="table">
              <thead><tr><th>Position</th><th className="right">Taxable</th><th className="right">Tax</th></tr></thead>
              <tbody>{positions.map(([key, p]) => (
                <tr key={key}>
                  <td>{p.regime_label}{positions.length > 1 && key === r.comparison.recommended && <> <Chip tone="chip-good"><Icon.Check size={11} />Lowest</Chip></>}</td>
                  <td className="right">{taxMoney(p.taxable_income, currency)}</td>
                  <td className="right">{taxMoney(p.total_tax, currency)}</td>
                </tr>
              ))}</tbody>
            </table>
          ) : (
            <HBars label="Total tax by filing position" currency={currency} format={(v) => taxMoney(v, currency)}
              items={positions.map(([key, p]) => ({
                name: p.regime_label.replace(/ \(.*\)$/, ""),
                total: p.total_tax,
                detail: `taxable ${taxMoney(p.taxable_income, currency)}${key === r.comparison.recommended ? " · lowest" : ""}`,
              }))} />
          )}
          {positions.length > 1 && recommended && !positionsTable && (
            <p className="card-sub" style={{ marginTop: 10 }}>Lowest: <b className="muted">{recommended.regime_label}</b></p>
          )}
          {r.comparison.breakeven_extra_deductions && (
            <p className="card-sub" style={{ marginTop: 10 }}>
              The old regime would need {taxMoney(r.comparison.breakeven_extra_deductions, currency)} more in deductions to break even.
            </p>
          )}
          {r.comparison.notes.map((n) => <p key={n} className="card-sub" style={{ marginTop: 8 }}>{n}</p>)}
        </Card>

        <Card title="Return to file" action={<Chip tone={r.forms.must_file ? "chip-warn" : "chip-neutral"}>{r.forms.must_file ? "Must file" : "Filing optional"}</Chip>}>
          <div className="form-name">{r.forms.title}</div>
          <ul className="notes">{r.forms.reasons.map((x) => <li key={x}>{x}</li>)}</ul>
          {r.forms.schedules.length > 0 && <p className="card-sub" style={{ marginTop: 8 }}>With {r.forms.schedules.join(", ")}</p>}
          {r.forms.caveats.length > 0 && (
            <div className="caveats">
              <h4 className="mini-head">Before relying on this</h4>
              <ul className="notes">{r.forms.caveats.map((x) => <li key={x}>{x}</li>)}</ul>
            </div>
          )}
          {r.forms.must_file_reasons.length > 0 && (
            <details className="options"><summary><Icon.Chevron size={12} /> Why filing is required</summary>
              <ul className="notes">{r.forms.must_file_reasons.map((x) => <li key={x}>{x}</li>)}</ul>
            </details>
          )}
          {Object.keys(r.forms.ruled_out).length > 0 && (
            <details className="options"><summary><Icon.Chevron size={12} /> Forms ruled out</summary>
              <ul className="notes">{Object.entries(r.forms.ruled_out).map(([form, why]) => <li key={form}><b>{form}</b>: {why}</li>)}</ul>
            </details>
          )}
        </Card>
      </div>

      <Card title="Points to resolve before filing" subtitle={r.flags.length ? "Most serious first. Each names the rule and the transactions behind it." : undefined}>
        {r.flags.length === 0 ? <p className="muted" style={{ margin: 0 }}>Nothing flagged.</p> : (
          <ul className="flags">{r.flags.map((f, i) => <FlagItem key={i} flag={f} currency={currency} />)}</ul>
        )}
      </Card>

      {r.reported && r.reported.rows.length > 0 && (
        <Card title={`Match against ${r.reported.statement}`}
          subtitle={`${r.reported.issues} item${r.reported.issues === 1 ? "" : "s"} to fix · ${taxMoney(r.reported.credits_applied, currency)} of reported tax credits applied`}>
          <table className="table">
            <thead><tr><th>Item</th><th className="right">Reported</th><th className="right">Declared</th><th style={{ paddingLeft: 12 }}>Status</th></tr></thead>
            <tbody>{r.reported.rows.map((row) => {
              const meta = RECON[row.status] ?? RECON.info;
              return (
                <tr key={row.item}>
                  <td><span className="desc">{row.item}</span>{row.status !== "match" && <span className="sub">{row.action}</span>}</td>
                  <td className="right">{taxMoney(row.reported, currency)}</td>
                  <td className="right">{taxMoney(row.declared, currency)}</td>
                  <td style={{ paddingLeft: 12 }}><Chip tone={meta.tone}>{row.status === "match" ? <Icon.Check size={11} /> : <Icon.Alert size={11} />}{meta.label}</Chip></td>
                </tr>
              );
            })}</tbody>
          </table>
          {r.reported.notes.map((n) => <p key={n} className="card-sub" style={{ marginTop: 8 }}>{n}</p>)}
        </Card>
      )}

      <ComputationSheet report={r} />

      <Card title="Dates">
          <ol className="deadlines">
            {r.deadlines.map((d) => (
              <li key={d.key} className={`deadline deadline-${d.status}`}>
                <span className="deadline-date num">{longDate(d.date)}</span>
                <span className="deadline-label">{d.label}{d.note && <span className="sub">{d.note}</span>}</span>
                <Chip tone={d.status === "due_soon" ? "chip-warn" : d.status === "passed" ? "chip-neutral" : "chip-accent"}>
                  {d.status === "passed" ? "Passed" : daysLabel(d.days_left)}
                </Chip>
              </li>
            ))}
          </ol>
      </Card>

      <Card title="Advance tax / estimated payments"
          action={r.advance_tax.applicable && Number(r.advance_tax.total_interest) > 0 && <Chip tone="chip-bad">Interest {taxMoney(r.advance_tax.total_interest, currency)}</Chip>}>
          {r.advance_tax.installments.length > 0 && (
            <table className="table">
              <thead><tr><th>Due</th><th className="right">Needed</th><th className="right">Paid</th><th className="right">Interest</th></tr></thead>
              <tbody>{r.advance_tax.installments.map((i) => (
                <tr key={i.due}>
                  <td><span className="desc">{longDate(i.due)}</span><span className="sub">{i.label}</span></td>
                  <td className="right">{taxMoney(i.required, currency)}</td>
                  <td className="right">{taxMoney(i.paid_by_due, currency)}</td>
                  <td className="right">{taxMoney(i.interest, currency)}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
          <ul className="notes">{r.advance_tax.notes.map((n) => <li key={n}>{n}</li>)}</ul>
      </Card>

      <Card title="Lawful ways to pay less" subtitle="Each saving is an exact recomputation of your return, not an estimate."
        action={Number(r.plan.total_saving_if_all) > 0 && <Chip tone="chip-good">up to {taxMoney(r.plan.total_saving_if_all, currency)}</Chip>}>
        {r.plan.suggestions.length === 0 && r.plan.missed.length === 0 && <p className="muted" style={{ margin: 0 }}>No saving found within the rules for this year.</p>}
        <ul className="plan">{r.plan.suggestions.map((s) => <SuggestionItem key={s.key} s={s} currency={currency} />)}</ul>
        {r.plan.missed.length > 0 && (
          <>
            <h4 className="mini-head" style={{ marginTop: 14 }}>Missed for this year (do them next year)</h4>
            <ul className="plan">{r.plan.missed.map((s) => <SuggestionItem key={s.key} s={s} currency={currency} missed />)}</ul>
          </>
        )}
        {r.plan.ideas.length > 0 && <ul className="notes" style={{ marginTop: 10 }}>{r.plan.ideas.map((x) => <li key={x}>{x}</li>)}</ul>}
      </Card>

      <div className="grid-2">
        <Card title="Read from your bank" subtitle={r.bank ? `${r.bank.transactions_in_period} transactions in the tax year${r.bank.transactions_other_currency ? `, ${r.bank.transactions_other_currency} in another currency (ignored)` : ""}` : "No bank data"}>
          {r.bank && r.bank.applied.length > 0 ? (
            <table className="table">
              <tbody>{r.bank.applied.map((a) => (
                <tr key={a.field}><td><span className="desc mono">{a.field}</span><span className="sub">{a.note}</span></td><td className="right">{taxMoney(a.amount, currency)}</td></tr>
              ))}</tbody>
            </table>
          ) : <p className="muted" style={{ margin: 0, fontSize: 13 }}>Nothing taken from the bank data. Figures in your profile always win.</p>}
          {r.bank && r.bank.candidates.filter((x) => x.kind !== "undeclared_income").length > 0 && (
            <>
              <h4 className="mini-head" style={{ marginTop: 12 }}>Documents to get</h4>
              <ul className="notes">{r.bank.candidates.filter((x) => x.kind !== "undeclared_income").map((x) => <li key={x.title}><b>{x.title}</b> ({taxMoney(x.amount, currency)}): {x.action}</li>)}</ul>
            </>
          )}
        </Card>
        <Card title="Document checklist">
          <ul className="doc-list">{r.documents.map((d) => <li key={d}><span className="doc-box" aria-hidden="true" />{d}</li>)}</ul>
        </Card>
      </div>

      <Card title="Working notes and sources">
        <ul className="notes">
          {[...c.warnings, ...r.notes, ...c.assumptions, ...r.pack.notes].map((n, i) => <li key={i}>{n}</li>)}
        </ul>
        <ul className="sources">
          {r.pack.sources.map((s) => <li key={s.url}><a href={s.url} target="_blank" rel="noreferrer noopener">{s.title}</a></li>)}
        </ul>
        <p className="disclaimer"><Icon.Shield size={13} />{r.disclaimer}</p>
      </Card>
    </section>
  );
}

export function TaxEmpty({ onSample, busy }: { onSample: () => void; busy: boolean }) {
  return (
    <section className="board" aria-label="Tax review">
      <Card>
        <div className="empty" style={{ margin: "24px 0" }}>
          <div className="empty-mark"><Icon.File size={26} /></div>
          <h3>Prepare your return the way a CA would</h3>
          <p style={{ maxWidth: "52ch" }}>
            Fill in your profile on the left and press <b>Compute and verify</b>. You get the tax under every
            option, the return form, deadlines, interest, points to fix, savings, and a workpaper to hand
            to your CA / CPA. India, the US, the UK and Australia are built in; other countries are added as rule packs.
          </p>
          <button type="button" className="button button-primary" onClick={onSample} disabled={busy}>
            <Icon.Spark size={14} />Try the India example
          </button>
        </div>
      </Card>
    </section>
  );
}
