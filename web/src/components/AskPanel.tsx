import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api";
import { ITEM, answerLines, money, monthLabel, monthName, readable, splitFigures, type Row } from "../format";
import { DEVICE, ONLINE } from "../where";
import type { Answer, Dataset, Evidence, Provider, Goal } from "../types";
import { Icon, Segmented } from "./ui";

interface Turn { id: number; file: string; question: string; answer?: Answer; error?: string; provider: string | null }

const LOCAL = `On this ${DEVICE}`;

function providerName(providers: Provider[], id: string | null): string {
  return id === null ? LOCAL : (providers.find((p) => p.id === id)?.label ?? id).split(" · ")[0];
}

function suggestionsFor(dataset: Dataset | null): string[] {
  const months = dataset?.months ?? [];
  if (!months.length) return [];
  const last = monthName(months[months.length - 1]);
  const prev = months.length > 1 ? monthName(months[months.length - 2]) : null;
  const spent = Number(dataset?.monthly_spending.find((m) => m.month === months[months.length - 1])?.total ?? 0) > 0;
  if (!spent && dataset?.directions.income) {
    return [`How much money came in during ${last}?`, `Who paid me in ${last}?`, `What was my biggest deposit in ${last}?`];
  }
  return [
    `Where did I spend the most in ${last}?`,
    prev ? `Why did my ${last} spending change?` : `How much did I spend in ${last}?`,
    `What were my biggest expenses in ${last}?`,
    prev ? `Compare ${prev} and ${last}` : `Break down ${last} by category`,
  ];
}

const COACH_STARTERS = [
  "How am I doing, honestly?",
  "Where could I cut back without it hurting?",
  "Help me have more left over each month",
  "What should I watch out for next month?",
];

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

/** One step at a time. The steps follow a clock: the server sends its answer in one piece. */
function Working({ model }: { model: string | null }) {
  const steps = model
    ? ["Reading your question", "Deciding what to look at", "Looking through your payments", "Working it out", "Checking every amount"]
    : ["Reading your question", "Finding the payments", "Adding them up", "Checking the total"];
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => setTick((n) => n + 1), 1400);
    return () => window.clearInterval(timer);
  }, []);
  const late = model !== null && tick >= 16;
  const text = late ? `${model} is slow right now, still waiting` : steps[Math.min(tick, steps.length - 1)];
  return (
    <div className="working">
      <span className="working-bars" aria-hidden="true"><i /><i /><i /><i /></span>
      <span className="sr-only">Working on your answer</span>
      <span key={text} className="working-step" aria-hidden="true">{text}</span>
    </div>
  );
}

function rowsFrom(evidence: Evidence[]): { rows: Row[]; currency: string | null }[] {
  const text = (value: unknown) => (typeof value === "string" ? value : null);
  return evidence.filter((e) => e.success && e.result_summary).map((e) => {
    const s = e.result_summary as Record<string, unknown>;
    const list = (s.categories ?? s.top_categories ?? s.top_merchants ?? s.largest ?? []) as Record<string, unknown>[];
    const rows = list.map((r) => ({
      name: text(r.category) ?? text(r.merchant) ?? "",
      total: text(r.total) ?? text(r.amount) ?? "",
    })).filter((r) => r.name && r.total);
    return { rows, currency: text(s.currency) };
  });
}

/** The verified rows an answer talks about, if it lists several of them. */
function rowsInAnswer(answer: Answer, text: string): { rows: Row[]; currency: string | null } {
  let best: { rows: Row[]; currency: string | null } = { rows: [], currency: null };
  for (const { rows, currency } of rowsFrom(answer.evidence)) {
    const named = rows.filter((r) => text.includes(money(r.total, currency)) && text.includes(r.name));
    if (named.length >= 3 && named.length > best.rows.length) best = { rows: named, currency };
  }
  return best;
}

function Prose({ text }: { text: string }) {
  return <>{splitFigures(text).map((part, i) => part.figure ? <strong key={i} className="amount">{part.text}</strong> : <span key={i}>{part.text}</span>)}</>;
}

function AnswerBody({ answer }: { answer: Answer }) {
  const text = readable(answer.response);
  const { rows: found, currency } = rowsInAnswer(answer, text);
  const { lines, listed } = answerLines(text, found, currency);
  const rows = listed ? found : [];
  const most = Math.max(...rows.map((r) => Number(r.total)), 1);
  const plain = lines.filter((l) => !ITEM.test(l));
  const items = lines.filter((l) => ITEM.test(l));
  const note = plain.length > 1 && plain[plain.length - 1].startsWith("Not counted:") ? plain.pop() : null;
  return (
    <>
      {plain.map((line, i) => <p key={i} className={i === 0 ? "answer-lead" : "answer-text"}><Prose text={line} /></p>)}
      {items.length > 0 && <ul className="answer-list">{items.map((line, i) => <li key={i}><Prose text={line.replace(ITEM, "")} /></li>)}</ul>}
      {rows.length > 0 && (
        <ol className="mini-bars">
          {rows.map((r, i) => (
            <li key={`${r.name}-${i}`} style={{ animationDelay: `${i * 35}ms` }}>
              <span className="mini-name" title={r.name}>{r.name}</span>
              <span className="mini-total">{money(r.total, currency)}</span>
              <span className="mini-track" aria-hidden="true"><span style={{ width: `${Math.max((Number(r.total) / most) * 100, 1)}%` }} /></span>
            </li>
          ))}
        </ol>
      )}
      {note && <p className="answer-note"><Icon.Swap size={15} /><span><Prose text={note} /></span></p>}
    </>
  );
}

const TOOL_WORDS: Record<string, string> = {
  spending_summary: "Added up your spending",
  category_analysis: "Added up each category",
  merchant_analysis: "Added up each shop",
  noteworthy_transactions: "Sorted your payments by size",
  period_comparison: "Compared the two months",
};

function evidenceLabel(e: Evidence): string {
  const s = e.result_summary ?? {};
  const months = [s.period_label, s.period_a_label, s.period_b_label].filter((m): m is string => typeof m === "string");
  const words = TOOL_WORDS[e.action_name] ?? "Checked your data";
  return months.length ? `${words}: ${months.map((m) => /^\d{4}-\d{2}$/.test(m) ? monthLabel(m, true) : m).join(" and ")}` : words;
}

function checkLabel(a: Answer, model: string | null): { text: string; tone: "good" | "warn" } | null {
  if (a.response_status === "verified") {
    if (a.termination_reason === "outlook") return { text: "Expected from your past payments, not certain", tone: "good" };
    if (a.termination_reason === "model_fallback") return { text: `Worked out and checked on this ${DEVICE}`, tone: "good" };
    return { text: a.model && model ? `Amounts checked · worded by ${model}` : "Amounts checked", tone: "good" };
  }
  if (a.response_status === "ambiguous" || a.response_status === "unsupported") return null; // the reply says it all
  return { text: "This could not be fully checked", tone: "warn" };
}

/** The coach's own words, in the order it wrote them. */
function CoachBody({ text }: { text: string }) {
  const blocks: { list: boolean; lines: string[] }[] = [];
  for (const line of readable(text).split("\n").map((l) => l.trim()).filter(Boolean)) {
    const list = ITEM.test(line), last = blocks[blocks.length - 1];
    if (last && last.list && list) last.lines.push(line);
    else blocks.push({ list, lines: [line] });
  }
  return <>{blocks.map((b, i) => b.list
    ? <ul key={i} className="answer-list">{b.lines.map((line, j) => <li key={j}><Prose text={line.replace(ITEM, "")} /></li>)}</ul>
    : <p key={i} className="coach-text"><Prose text={b.lines[0]} /></p>)}</>;
}

function GoalOffer({ goal, goals, onGoal }: { goal: Goal; goals: Goal[]; onGoal: (goal: Goal) => void }) {
  const set = goals.some((g) => g.kind === goal.kind && g.name.toLowerCase() === goal.name.toLowerCase() && g.amount === goal.amount && g.currency === goal.currency);
  const amount = money(goal.amount, goal.currency);
  const words = goal.kind === "save" ? `Keep at least ${amount} a month` : `Spend at most ${amount} a month${goal.kind === "all" ? "" : ` on ${goal.name}`}`;
  return (
    <div className="goal-offer">
      <span>{words}</span>
      <button type="button" className="button button-small" disabled={set} onClick={() => onGoal(goal)}>{set ? "Goal set" : "Set goal"}</button>
    </div>
  );
}

function AnswerCard({ turn, model, goals, onGoal }: { turn: Turn; model: string | null; goals: Goal[]; onGoal: (goal: Goal) => void }) {
  const a = turn.answer;
  if (turn.error) {
    return <div className="alert alert-bad" role="alert"><div className="alert-title"><Icon.Alert size={16} />Couldn't answer</div><p>{turn.error}</p></div>;
  }
  if (!a) return <Working model={model} />;
  // The extra steps are already in the list of checks above.
  const notes = a.notes.filter((n) => !n.startsWith("follow-up action added"));
  const check = checkLabel(a, model);
  return (
    <article className="answer">
      {a.termination_reason === "coach" ? <CoachBody text={a.response} /> : <AnswerBody answer={a} />}
      {a.proposal && <GoalOffer goal={a.proposal} goals={goals} onGoal={onGoal} />}
      {check && (
        <details className="work">
          <summary className={`tone-${check.tone}`}>
            {check.tone === "good" ? <Icon.Check size={14} strokeWidth={2.6} /> : <Icon.Alert size={14} />}
            {check.text}<Icon.Chevron size={12} className="work-chevron" />
          </summary>
          <div className="work-body">
            {a.steps && a.steps.length > 0 && <ul className="work-steps">{a.steps.map((step) => <li key={step}>{readable(step)}</li>)}</ul>}
            {a.evidence.length > 0 && (
              <ul className="work-steps">
                {a.evidence.map((e, i) => {
                  const trust = a.verification.find((v) => v.tool === e.action_name)?.trust;
                  return <li key={i}>{evidenceLabel(e)}<span className="faint">{!e.success ? " · failed" : trust === "verified" ? " · a second calculation agreed" : " · not confirmed"}</span></li>;
                })}
              </ul>
            )}
            {notes.length > 0 && <ul className="notes">{notes.map((n, i) => <li key={i}>{readable(n)}</li>)}</ul>}
            {a.model && <p className="faint">Every amount was looked up in your data. The check can't tell if {model ?? "the model"} matched it to the right name, so read explanations with care.</p>}
            {!ONLINE && ( // only useful to whoever runs the code
              <details className="work-log">
                <summary>Technical log</summary>
                {a.errors.length > 0 && <ul className="notes">{a.errors.map((n, i) => <li key={i}>{n}</li>)}</ul>}
                <ol>{a.trajectory.map((t, i) => <li key={i}><b>{t.stage}</b> {t.description}</li>)}</ol>
                <p>{[a.model, a.duration_ms != null && `${(a.duration_ms / 1000).toFixed(2)} s`, `run ${a.execution_id}`].filter(Boolean).join(" · ")}</p>
              </details>
            )}
          </div>
        </details>
      )}
    </article>
  );
}

/** Shown before a model may answer: what it gets, and what it never gets. */
function ModelNotice({ provider, name, onAccept, onCancel }: {
  provider: string; name: string; onAccept: () => void; onCancel: () => void;
}) {
  const online = provider === "gemini";
  const accept = useRef<HTMLButtonElement>(null);
  useEffect(() => { accept.current?.focus(); }, []);
  return (
    <div className="notice-wrap" onKeyDown={(e) => { if (e.key === "Escape") { e.nativeEvent.stopImmediatePropagation(); onCancel(); } }}>
      <div className="notice" role="dialog" aria-labelledby="notice-title">
        <h3 id="notice-title">{online ? `What ${name} sees` : `${name} runs a model on your own machine`}</h3>
        <p>{name} leads the conversation: it decides what to look up and words the answer. The sums are always done here.</p>
        <div className="notice-lists">
          <div>
            <h4>{online ? "Sent to Google" : "Given to the model"}</h4>
            <ul>
              <li>This conversation, as you type it</li>
              <li>Totals by month, shop and category</li>
              <li>Single payments it looks up: date, amount and name</li>
              <li>Your goals</li>
              <li>Names of shops and people you paid</li>
            </ul>
          </div>
          <div className="notice-never">
            <h4>Never {online ? "sent" : "given"}</h4>
            <ul>
              <li>Your statement file</li>
              <li>Account number and balance</li>
              <li>UPI IDs and reference numbers</li>
              <li>Bank descriptions</li>
            </ul>
          </div>
        </div>
        {online && <p>On Google's free plan, Google may use what it receives to improve its products.</p>}
        <div className="notice-actions">
          <button type="button" className="button" onClick={onCancel}>Stay private</button>
          <button type="button" ref={accept} className="button button-primary" onClick={onAccept}>Use {name}</button>
        </div>
      </div>
    </div>
  );
}

/** Short questions that carry on from the last answer. */
function followUps(turn: Turn, months: string[]): string[] {
  const a = turn.answer;
  if (!a || a.response_status !== "verified" || a.periods.length !== 1) return [];
  const before = months[months.indexOf(a.periods[0]) - 1];
  if (!before) return [];
  const total = a.intent === "spending_summary" && !a.termination_reason;
  return [...(total ? ["Why?"] : []), `And ${monthName(before)}?`];
}

export function AskPanel({ goals, onGoal, onClose, dataset, providers, initialQuestion, request = null, mode = "spending", taxReady = false, jurisdiction = null }: {
  goals: Goal[];
  onGoal: (goal: Goal) => void;
  onClose: () => void; // used where the chat opens over the page
  dataset: Dataset | null;
  providers: Provider[];
  initialQuestion?: string | null;
  request?: { id: number; question: string } | null; // asked from elsewhere on the page
  mode?: "spending" | "tax";
  taxReady?: boolean;
  jurisdiction?: string | null;
}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [choice, setProvider] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<string | null>(null);
  const [accepted, setAccepted] = useState<string[]>([]); // asked again after a reload
  const scroller = useRef<HTMLDivElement>(null);
  const asked = useRef(false);
  const answered = useRef(0);
  const file = dataset ? `${dataset.source}|${dataset.transactions}` : "";
  const nextId = useRef(1);
  const tax = mode === "tax";
  const provider = tax ? null : choice; // tax questions never leave this computer

  useEffect(() => {
    // Bring the newest question to the top, so a long answer is read from its start.
    const box = scroller.current;
    const latest = box?.querySelector<HTMLElement>(".turn:last-of-type");
    if (box && latest) box.scrollTo({ top: latest.offsetTop - box.offsetTop - 14 });
  }, [turns]);

  async function ask(question: string) {
    const text = question.trim();
    if (!text || busy) return;
    const id = nextId.current++;
    const last = turns[turns.length - 1];
    const previous = !tax && last?.file === file && !last.answer?.intent.startsWith("tax") ? last.answer?.request ?? null : null;
    setTurns((t) => [...t, { id, file, question: text, provider }]);
    setDraft("");
    setBusy(true);
    try {
      const history = turns.filter((t) => t.file === file && t.provider !== null && t.answer?.response_status === "verified")
        .slice(-6).map((t) => ({ question: t.question, answer: t.answer!.response }));
      const answer = await api.ask(text, provider, provider === null ? previous : null, provider === null ? null : { history, goals });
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

  const shownFile = useRef("");
  useEffect(() => {
    // Answers about the last file must not be read as being about the new one.
    if (shownFile.current && file && shownFile.current !== file) setTurns([]);
    if (file) shownFile.current = file;
  }, [file]);

  useEffect(() => {
    if (request && request.id !== answered.current) {
      answered.current = request.id;
      void ask(request.question);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [request]);

  const usable = providers.filter((p) => p.available);
  const suggestions = tax ? (taxReady ? taxSuggestions(jurisdiction) : []) : provider !== null ? COACH_STARTERS : suggestionsFor(dataset);
  const latest = turns[turns.length - 1];
  const carryOn = !tax && latest?.file === file ? followUps(latest, dataset?.months ?? []) : [];
  const next = [...carryOn, ...suggestions.filter((q) => !turns.some((t) => t.question === q || t.answer?.request === q))]
    .slice(0, carryOn.length ? 3 : 2);

  return (
    <section className="card ask" aria-label="Ask">
      <div className="ask-head">
        <h2 className="ask-title">{tax ? "Ask about your taxes" : "Ask about your money"}</h2>
        {turns.length > 0 && <button type="button" className="button button-ghost button-small" onClick={() => setTurns([])}>Start over</button>}
        <button type="button" className="icon-button ask-close" onClick={onClose} aria-label="Close chat"><Icon.X size={18} /></button>
      </div>

      <div className="conversation" ref={scroller} aria-live="polite">
        {turns.length === 0 ? (
          <div className="ask-start">
            <p>{tax
              ? taxReady ? "Ask about regimes, forms, deadlines, notices or savings." : "Work out your return first, then ask about it here."
              : provider !== null ? "Talk to it like a person. It looks things up as it goes." : "Ask in your own words, or start with one of these."}</p>
            <div className="starters">
              {suggestions.map((q) => <button key={q} type="button" className="starter" onClick={() => void ask(q)}>{q}<Icon.Send size={14} /></button>)}
            </div>
          </div>
        ) : turns.map((turn, i) => (
          <div key={turn.id} className="turn">
            <div className="question">{turn.question}</div>
            {turn.answer?.understood_as && <p className="taken-as">Taken as: {readable(turn.answer.understood_as)}</p>}
            <AnswerCard turn={turn} goals={goals} onGoal={onGoal} model={turn.provider === null ? null : providerName(providers, turn.provider)} />
            {i === turns.length - 1 && turn.answer && next.length > 0 && (
              <div className="follow-ups">
                {next.map((q) => <button key={q} type="button" className="suggestion" onClick={() => void ask(q)}>{q}</button>)}
              </div>
            )}
          </div>
        ))}
      </div>

      <form className="composer" onSubmit={(e) => { e.preventDefault(); void ask(draft); }}>
        <div className="composer-box">
          <label htmlFor="question" className="sr-only">Your question</label>
          <textarea id="question" rows={1} value={draft} maxLength={500} placeholder={tax ? "Ask a tax question" : "Ask a question"}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void ask(draft); } }} />
          <button type="submit" className="button button-primary send" disabled={busy || !draft.trim()} aria-label="Ask">
            <Icon.Send size={16} />
          </button>
        </div>
        {!tax && usable.length > 1 && (
          <Segmented role="group" label="Who answers" value={provider}
            onChange={(id) => { if (id === null || accepted.includes(id)) setProvider(id); else setPending(id); }}
            options={usable.map((p) => ({ value: p.id, label: providerName(providers, p.id), title: p.note }))} />
        )}
        <p className={`where${provider === "gemini" ? " where-out" : ""}`}>
          {provider === "gemini" ? <Icon.Cloud size={14} /> : <Icon.Lock size={13} />}
          <span>{provider === "gemini"
            ? <>Google gets this chat, totals and shop names, not your statement. <button type="button" className="link-button" onClick={() => setPending("gemini")}>See what is sent</button></>
            : tax ? "Private. Estimates to review with a CA or CPA; nothing is filed or paid."
              : `Private. Nothing leaves this ${DEVICE}.`}</span>
        </p>
      </form>
      {pending && !tax && (
        <ModelNotice provider={pending} name={providerName(providers, pending)}
          onAccept={() => { setAccepted((a) => [...a, pending]); setProvider(pending); setPending(null); }}
          onCancel={() => { setProvider(null); setPending(null); }} />
      )}
    </section>
  );
}
