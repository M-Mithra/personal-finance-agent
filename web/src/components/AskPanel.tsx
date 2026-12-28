import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api";
import { monthLabel, splitFigures, titleCase } from "../format";
import type { Answer, Dataset, Evidence, Provider } from "../types";
import { Icon, Segmented, StatusBadge, TrustChip } from "./ui";

interface Turn { id: number; question: string; answer?: Answer; error?: string; provider: string | null }

function suggestionsFor(dataset: Dataset | null): string[] {
  const months = dataset?.months ?? [];
  if (!months.length) return [];
  const last = monthLabel(months[months.length - 1], true).split(" ")[0];
  const prev = months.length > 1 ? monthLabel(months[months.length - 2], true).split(" ")[0] : null;
  return [
    `How much did I spend in ${last}?`,
    prev ? `Why did my ${last} spending change?` : `What were my biggest expenses in ${last}?`,
    prev ? `Compare ${prev} and ${last}` : `Break down ${last} by category`,
    `Where did I spend the most in ${last}?`,
    `What were my biggest expenses in ${last}?`,
    "Should I invest in stocks?",
  ].filter((q, i, all) => all.indexOf(q) === i).slice(0, 5);
}

function taxSuggestions(jurisdiction: string | null): string[] {
  return [
    "How much tax do I owe?",
    jurisdiction === "IN" ? "Old or new regime?" : "Should I itemize or take the standard deduction?",
    jurisdiction === "IN" ? "Which ITR should I file?" : "Which forms do I need to file?",
    "Any red flags before I file?",
    "How can I save tax legally?",
    "When is the last date to file?",
  ].filter((q) => jurisdiction === "US" || !q.includes("itemize"));
}

function ProofTrail({ answer }: { answer: Answer }) {
  const stages = new Set(answer.trajectory.map((t) => t.stage));
  const trusts = answer.verification.map((v) => v.trust);
  const recognized = answer.intent_status === "recognized";
  type State = "done" | "fail" | "skip";
  const steps: { label: string; state: State }[] = [
    { label: "Understood", state: recognized ? "done" : "fail" },
    { label: "Planned", state: stages.has("plan") || answer.tools.length ? "done" : "skip" },
    { label: answer.tools.length ? `Computed · ${answer.tools.length}` : "Computed", state: answer.tools.length ? "done" : "skip" },
    {
      label: trusts.length ? `Verified · ${trusts.filter((t) => t === "verified").length}/${trusts.length}` : "Verified",
      state: !trusts.length ? "skip" : trusts.every((t) => t === "verified") ? "done" : "fail",
    },
    { label: "Answered", state: answer.response_status === "verified" ? "done" : recognized ? "fail" : "skip" },
  ];
  return (
    <div className="proof" aria-label="How this answer was produced">
      {steps.map((step, index) => (
        <span key={step.label} style={{ display: "contents" }}>
          {index > 0 && <span className="proof-link" aria-hidden="true" />}
          <span className={`proof-step ${step.state}`}>
            <span className="proof-dot">{step.state === "done" ? <Icon.Check size={10} strokeWidth={3.5} /> : step.state === "fail" ? <Icon.X size={10} strokeWidth={3.5} /> : null}</span>
            {step.label}
          </span>
        </span>
      ))}
    </div>
  );
}

const EVIDENCE_KEYS: Record<string, [string, string][]> = {
  spending_summary: [["period_label", "Period"], ["total", "Total"], ["transaction_count", "Transactions"]],
  period_comparison: [["period_a_label", "From"], ["period_b_label", "To"], ["total_a", "Before"], ["total_b", "After"], ["absolute_difference", "Change"], ["percentage_difference", "Change %"]],
  category_analysis: [["period_label", "Period"], ["total_spending", "Total"], ["category_count", "Categories"]],
  merchant_analysis: [["period_label", "Period"], ["total_spending", "Total"], ["merchant_count", "Merchants"]],
  noteworthy_transactions: [["period_label", "Period"], ["largest_count", "Listed"]],
};

function EvidenceItem({ item, trust }: { item: Evidence; trust?: string }) {
  const summary = item.result_summary ?? {};
  const keys = EVIDENCE_KEYS[item.action_name] ?? [];
  return (
    <div className="evidence-item">
      <strong>{titleCase(item.action_name)}</strong>
      {trust && <TrustChip trust={trust} />}
      <div className="kv">
        {item.success ? keys.filter(([k]) => summary[k] != null).map(([k, label]) => (
          <span key={k}>{label} <b>{String(summary[k])}</b></span>
        )) : <span style={{ color: "var(--bad-ink)" }}>{item.error}</span>}
      </div>
    </div>
  );
}

function AnswerCard({ turn }: { turn: Turn }) {
  const a = turn.answer;
  if (turn.error) {
    return <div className="alert alert-bad" role="alert"><div className="alert-title"><Icon.Alert size={16} />Couldn't answer</div><p>{turn.error}</p></div>;
  }
  if (!a) {
    return <div className="thinking" aria-live="polite"><span className="pulse" />Understanding, computing, verifying…</div>;
  }
  const trustFor = (tool: string) => a.verification.find((v) => v.tool === tool)?.trust;
  return (
    <article className="answer">
      <p className="answer-text">
        {splitFigures(a.response).map((part, i) => part.figure
          ? <span key={i} className="figure" title="Computed by a deterministic tool and independently re-verified">{part.text}</span>
          : <span key={i}>{part.text}</span>)}
      </p>
      <div className="answer-meta">
        <StatusBadge status={a.response_status} />
        {a.model && <span className="chip chip-neutral" title="Model used to plan the steps; figures still come from tools">{a.model}</span>}
        {a.duration_ms != null && <span className="faint" style={{ fontSize: 11.5 }}>{a.duration_ms < 1000 ? `${Math.max(1, Math.round(a.duration_ms))} ms` : `${(a.duration_ms / 1000).toFixed(1)} s`}</span>}
      </div>
      {a.intent_status === "recognized" && <ProofTrail answer={a} />}
      <details className="work">
        <summary><Icon.Chevron size={13} />Show the work</summary>
        <div className="work-body">
          {a.evidence.length > 0 && (
            <div className="work-section">
              <h4>Evidence</h4>
              <div className="evidence">{a.evidence.map((e, i) => <EvidenceItem key={i} item={e} trust={trustFor(e.action_name)} />)}</div>
            </div>
          )}
          {(a.errors.length > 0 || a.notes.length > 0) && (
            <div className="work-section">
              <h4>Notes</h4>
              <ul className="notes">{[...a.errors, ...a.notes].map((n, i) => <li key={i}>{n}</li>)}</ul>
            </div>
          )}
          <div className="work-section">
            <h4>Trace</h4>
            <ol className="timeline">
              {a.trajectory.map((t, i) => <li key={i}><span className="stage">{t.stage}</span>{t.description}</li>)}
            </ol>
          </div>
          <div className="faint mono">run {a.execution_id}</div>
        </div>
      </details>
    </article>
  );
}

export function AskPanel({ dataset, providers, initialQuestion, mode = "spending", taxReady = false, jurisdiction = null }: {
  dataset: Dataset | null;
  providers: Provider[];
  initialQuestion?: string | null;
  mode?: "spending" | "tax";
  taxReady?: boolean;
  jurisdiction?: string | null;
}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [provider, setProvider] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const asked = useRef(false);
  const nextId = useRef(1);

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight });
  }, [turns]);

  async function ask(question: string) {
    const text = question.trim();
    if (!text || busy) return;
    const id = nextId.current++;
    setTurns((t) => [...t, { id, question: text, provider }]);
    setDraft("");
    setBusy(true);
    try {
      const answer = await api.ask(text, provider);
      setTurns((t) => t.map((turn) => turn.id === id ? { ...turn, answer } : turn));
    } catch (error) {
      setTurns((t) => t.map((turn) => turn.id === id ? { ...turn, error: (error as ApiError).message } : turn));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (initialQuestion && dataset && !asked.current) {
      asked.current = true;
      void ask(initialQuestion);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQuestion, dataset]);

  const current = providers.find((p) => p.id === provider);
  const tax = mode === "tax";
  const suggestions = tax ? (taxReady ? taxSuggestions(jurisdiction) : []) : suggestionsFor(dataset);

  return (
    <section className="card ask" aria-label="Ask">
      <div className="ask-head">
        <div className="ask-head-row">
          <h2 className="card-title" style={{ fontSize: 15 }}>{tax ? "Ask about your taxes" : "Ask about your money"}</h2>
          {turns.length > 0 && <button type="button" className="button button-ghost" style={{ height: 28, fontSize: 12 }} onClick={() => setTurns([])}>Clear</button>}
        </div>
        {providers.length > 0 && (
          <div style={{ display: "grid", gap: 6 }}>
            <Segmented role="group" label="Reasoning" value={provider} onChange={setProvider}
              options={providers.map((p) => ({ value: p.id, label: p.label.split(" · ")[0], disabled: !p.available, title: `${p.label}: ${p.note}` }))} />
            <span className="provider-note">{current?.note ?? ""}</span>
          </div>
        )}
      </div>

      <div className="conversation" ref={scroller} aria-live="polite">
        {turns.length === 0 ? (
          <div className="empty">
            <div className="empty-mark"><Icon.Shield size={26} /></div>
            <h3>Answers you can check</h3>
            <p>{tax
              ? taxReady ? "Answers come from the verified computation, with the section of law and the rule pack named." : "Compute your return first; then ask about regimes, forms, deadlines, notices or savings."
              : "Every figure is computed from your transactions and independently recomputed before you see it."}</p>
            <div className="suggestions">
              {suggestions.map((q) => <button key={q} type="button" className="suggestion" onClick={() => void ask(q)}>{q}</button>)}
            </div>
          </div>
        ) : turns.map((turn) => (
          <div key={turn.id} style={{ display: "grid", gap: 10 }}>
            <div className="question">{turn.question}</div>
            <AnswerCard turn={turn} />
          </div>
        ))}
      </div>

      <form className="composer" onSubmit={(e) => { e.preventDefault(); void ask(draft); }}>
        <div className="composer-box">
          <label htmlFor="question" className="sr-only">Your question</label>
          <textarea id="question" rows={1} value={draft} maxLength={500} placeholder={tax ? "Ask a tax question…" : "Ask about your spending…"}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void ask(draft); } }} />
          <button type="submit" className="button button-primary send" disabled={busy || !draft.trim()} aria-label="Ask">
            <Icon.Send size={16} />
          </button>
        </div>
        <div className="composer-hint">
          <span>Enter to ask</span>
          <span>{tax ? "Estimates for review by a CA / CPA; never files or pays" : "Spending analysis only, no financial advice"}</span>
        </div>
      </form>
    </section>
  );
}
