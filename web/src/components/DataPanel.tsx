import { useRef, useState } from "react";
import { ApiError, api, type StatementOptions } from "../api";
import { longDate, money } from "../format";
import { DEVICE } from "../where";
import type { Dataset, Move, StatementReport } from "../types";
import { Card, Icon } from "./ui";

function Receipt({ report }: { report: StatementReport }) {
  const card = report.account_type === "card";
  const passed = report.checks.filter((c) => c.passed).length;
  const ok = report.reconciled;
  return (
    <div className="receipt" aria-label="Statement reconciliation">
      <div className="receipt-title">{card ? "Card statement" : "Statement"} proof</div>
      <hr className="receipt-rule" />
      <div className="receipt-row"><span>{card ? "Previous balance" : "Opening balance"}</span><span>{money(report.opening_balance)}</span></div>
      <div className="receipt-row"><span>{card ? "+ Charges" : "+ Money in"}</span><span>{money(card ? report.total_out : report.total_in)}</span></div>
      <div className="receipt-row"><span>{card ? "− Payments" : "− Money out"}</span><span>{money(card ? report.total_in : report.total_out)}</span></div>
      <hr className="receipt-rule" />
      <div className="receipt-row receipt-total"><span>= Computed</span><span>{money(report.computed_closing_balance)}</span></div>
      <div className="receipt-row"><span>Printed closing</span><span>{money(report.closing_balance)}</span></div>
      <div className="receipt-row"><span>Checks passed</span><span>{passed}/{report.checks.length}</span></div>
      <div className="stamp-wrap">
        <span className={`stamp${ok ? "" : " stamp-bad"}`}>
          {ok ? <Icon.Check size={13} strokeWidth={3} /> : <Icon.X size={13} strokeWidth={3} />}
          {ok ? "Reconciled" : report.status}
        </span>
      </div>
    </div>
  );
}

function Proof({ report }: { report: StatementReport }) {
  return (
    <>
      <Receipt report={report} />
      {report.notes.length > 0 && (
        <details className="options">
          <summary>{report.notes.length} note{report.notes.length > 1 ? "s" : ""} to review</summary>
          <ul className="notes">{report.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </details>
      )}
    </>
  );
}

function StatementFailure({ message, report }: { message: string; report?: StatementReport }) {
  const failed = report?.checks.filter((c) => !c.passed) ?? [];
  return (
    <div className="alert alert-bad" role="alert">
      <div className="alert-title"><Icon.Alert size={16} />Not loaded</div>
      <p>{message}</p>
      {report && (
        <>
          <p className="muted">{report.source}: {failed.length} of {report.checks.length} checks failed. Your previous data is still loaded.</p>
          <ul className="check-list">
            {failed.slice(0, 4).map((check) => (
              <li key={check.name}><Icon.X size={14} color="var(--bad)" /><span>{check.detail}</span></li>
            ))}
            {report.issues.slice(0, 3).map((issue) => (
              <li key={issue}><Icon.Alert size={14} color="var(--warn)" /><span>{issue}</span></li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

type Failure = { message: string; report?: StatementReport };

type Answer = (payee: string, kind: "own" | "spending" | "forget") => void;

function PayeeQuestions({ dataset, busy, onAnswer }: { dataset: Dataset; busy: boolean; onAnswer: Answer }) {
  const { questions_for_user: questions, own_payees: own } = dataset;
  if (dataset.kind === "sample" || (questions.length === 0 && own.length === 0)) return null;
  return (
    <Card title="Your own accounts" subtitle="Money you move to yourself is not spending">
      <div className="payee-list">
        {questions.map((q) => (
          <div className="alert alert-warn" key={`${q.payee}-${q.currency}`}>
            <div className="alert-title"><Icon.Alert size={16} />Is this your own account?</div>
            <p>
              <strong>{money(q.amount, q.currency)}</strong> went to <strong>{q.payee}</strong>{" "}
              {q.payments === "1" ? `on ${longDate(q.date)}` : `in ${q.payments} payments, the latest on ${longDate(q.date)}`}.
              {" "}That is {q.percent_of_spending}% of the spending in {dataset.files.length > 1 ? "these files" : "this file"}, and it is counted as spending for now.
            </p>
            <div className="payee-actions">
              <button type="button" className="button" disabled={busy} onClick={() => onAnswer(q.payee, "own")}>My own account</button>
              <button type="button" className="button" disabled={busy} onClick={() => onAnswer(q.payee, "spending")}>Real spending</button>
            </div>
          </div>
        ))}
        {own.map((payee) => (
          <div className="payee-own" key={payee}>
            <span><strong>{payee}</strong> is your own account, so it is left out of spending and income.</span>
            <button type="button" className="button button-ghost" disabled={busy} aria-label={`Undo for ${payee}`} onClick={() => onAnswer(payee, "forget")}>Undo</button>
          </div>
        ))}
      </div>
    </Card>
  );
}

function MoveQuestions({ moves, busy, onAnswer }: { moves: Move[]; busy: boolean; onAnswer: (id: string, same: boolean | null) => void }) {
  if (moves.length === 0) return null;
  return (
    <Card title="Between your files" subtitle="The same amount left one and reached another">
      <div className="payee-list">
        {moves.map((m) => m.same === null ? (
          <div className="alert alert-warn" key={m.id}>
            <div className="alert-title"><Icon.Alert size={16} />Is this the same money?</div>
            <p>
              <strong>{money(m.amount, m.currency)}</strong> went to <strong>{m.to}</strong> on {longDate(m.out_date)} ({m.out_file}), and
              the same amount came from <strong>{m.from}</strong> on {longDate(m.in_date)} ({m.in_file}). For now it counts as spending and as income.
            </p>
            <div className="payee-actions">
              <button type="button" className="button" disabled={busy} onClick={() => onAnswer(m.id, true)}>Yes, I moved it</button>
              <button type="button" className="button" disabled={busy} onClick={() => onAnswer(m.id, false)}>No, two payments</button>
            </div>
          </div>
        ) : (
          <div className="payee-own" key={m.id}>
            <span><strong>{money(m.amount, m.currency)}</strong> on {longDate(m.out_date)} {m.same ? "moved between your accounts, so it is not spending or income." : "is counted as two separate payments."}</span>
            <button type="button" className="button button-ghost" disabled={busy} aria-label={`Undo for ${money(m.amount, m.currency)}`} onClick={() => onAnswer(m.id, null)}>Undo</button>
          </div>
        ))}
      </div>
    </Card>
  );
}

export function DataPanel({ dataset, onLoaded }: { dataset: Dataset | null; onLoaded: (dataset: Dataset) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failures, setFailures] = useState<Failure[]>([]);
  const [options, setOptions] = useState<StatementOptions>({});

  async function run(task: () => Promise<Dataset>) {
    setBusy(true);
    setFailures([]);
    try {
      onLoaded(await task());
    } catch (error) {
      const e = error as ApiError;
      setFailures([{ message: e.message, report: e.statement }]);
    } finally {
      setBusy(false);
    }
  }

  async function upload(chosen: FileList | null) {
    // One at a time; a file that can't be used doesn't stop the others.
    const list = Array.from(chosen ?? []);
    setBusy(true);
    setFailures([]);
    const failed: Failure[] = [];
    for (const file of list) {
      try {
        onLoaded(await api.upload(file, options));
      } catch (error) {
        const e = error as ApiError;
        failed.push({ message: list.length > 1 ? `${file.name}: ${e.message}` : e.message, report: e.statement });
      }
    }
    setFailures(failed);
    setBusy(false);
  }

  const files = dataset?.files ?? [];
  const statements = files.filter((file) => file.statement);
  return (
    <aside className="rail" aria-label="Your data">
      <Card title={dataset && dataset.kind !== "sample" ? (files.length > 1 ? "Your files" : "Your file") : "Add your statement"}
        subtitle={dataset?.kind === "sample" ? "You are looking at made-up sample data" : undefined}>
        {files.length > 0 && (
          <ul className="file-list">
            {files.map((file) => (
              <li className="file-now" key={file.key}>
                <Icon.File size={20} />
                <div>
                  <div className="source-name">{file.name}</div>
                  <div className="faint">
                    {file.transactions} transactions
                    {file.date_range && <>, {longDate(file.date_range[0])} to {longDate(file.date_range[1])}</>}
                  </div>
                </div>
                <button type="button" className="icon-button" disabled={busy} aria-label={`Remove ${file.name}`} title="Remove this file"
                  onClick={() => void run(() => api.removeFile(file.key))}><Icon.X size={15} /></button>
              </li>
            ))}
          </ul>
        )}
        {dataset && dataset.kind !== "sample" && dataset.rejected_rows > 0 && (
          <p className="tone-warn">{dataset.rejected_rows} rows could not be read and are left out</p>
        )}
        {dataset && dataset.file_notes.length > 0 && (
          <ul className="file-notes">{dataset.file_notes.map((note) => <li key={note}>{note}</li>)}</ul>
        )}
        <div
          className={`dropzone${dataset && dataset.kind !== "sample" ? " dropzone-small" : ""}${over ? " over" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); void upload(e.dataTransfer.files); }}
        >
          <span className="dropzone-icon"><Icon.Upload size={22} /></span>
          <strong>{dataset && dataset.kind !== "sample" ? "Add another month or account" : "Drop your PDFs or CSVs here"}</strong>
          <span className="dropzone-hint">A PDF is used only if its own balances add up</span>
          <button type="button" className="button" disabled={busy} onClick={() => input.current?.click()} style={{ marginTop: 6 }}>
            <Icon.File size={15} />{busy ? "Checking…" : "Choose file"}
          </button>
          <input ref={input} type="file" accept=".csv,.pdf,.txt" hidden multiple onChange={(e) => { void upload(e.target.files); e.target.value = ""; }} />
        </div>
        <details className="options">
          <summary>Wrong dates or currency?</summary>
          <div className="options-grid">
            <label className="field">Currency
              <input className="input" placeholder="auto" maxLength={3} value={options.currency ?? ""}
                onChange={(e) => setOptions({ ...options, currency: e.target.value.toUpperCase() })} />
            </label>
            <label className="field">Year
              <input className="input" placeholder="auto" inputMode="numeric" value={options.year ?? ""}
                onChange={(e) => setOptions({ ...options, year: e.target.value })} />
            </label>
            <label className="field">Dates like 03/04
              <select className="select" value={options.date_order ?? ""} onChange={(e) => setOptions({ ...options, date_order: e.target.value as StatementOptions["date_order"] })}>
                <option value="">auto</option><option value="dmy">day first</option><option value="mdy">month first</option>
              </select>
            </label>
            <label className="field">Account
              <select className="select" value={options.account_type ?? ""} onChange={(e) => setOptions({ ...options, account_type: e.target.value as StatementOptions["account_type"] })}>
                <option value="">auto</option><option value="bank">bank</option><option value="card">credit card</option>
              </select>
            </label>
          </div>
        </details>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 12 }}>
          <span className="privacy-line" style={{ marginTop: 0 }}><Icon.Lock size={13} />Stays on this {DEVICE}</span>
          <button type="button" className="button button-ghost button-small" disabled={busy || dataset?.kind === "sample"} onClick={() => void run(api.useSample)}>Try the sample</button>
        </div>
        {failures.map((failure) => <div key={failure.message} style={{ marginTop: 12 }}><StatementFailure message={failure.message} report={failure.report} /></div>)}
      </Card>

      {dataset && <MoveQuestions moves={dataset.moves} busy={busy} onAnswer={(id, same) => void run(() => api.move(id, same))} />}

      {dataset && <PayeeQuestions dataset={dataset} busy={busy} onAnswer={(payee, kind) => void run(() => api.payee(payee, kind))} />}

      {statements.length > 0 && (
        <Card title={statements.length > 1 ? "Statement checks" : "Statement check"} subtitle="Every row proven against the printed balances">
          {statements.map(({ key, name, statement }) => statement && (
            statements.length === 1 ? <Proof key={key} report={statement} /> : (
              <details className="options proof" key={key}>
                <summary>{name}: {statement.reconciled ? "adds up" : statement.status}</summary>
                <Proof report={statement} />
              </details>
            )
          ))}
        </Card>
      )}
    </aside>
  );
}
