import { useEffect, useState } from "react";
import { ApiError, api } from "../api";
import { money, monthLabel } from "../format";
import { DEVICE } from "../where";
import type { Dataset, Goal, GoalProgress, Lever, Plan as PlanData } from "../types";
import { Months } from "./Overview";
import { Card, Icon } from "./ui";

export const goalKey = (g: Pick<Goal, "kind" | "name">) => `${g.kind}|${g.name.toLowerCase()}`;

function goalTitle(g: Pick<Goal, "kind" | "name">): string {
  return g.kind === "all" ? "All spending" : g.kind === "save" ? "Money left over" : g.name;
}

function goalWords(g: GoalProgress, daysLeft: number): { text: string; tone: string } {
  const amount = (value: string | null) => money((value ?? "0").replace("-", ""), g.currency);
  switch (g.status) {
    case "other_currency": return { text: `This goal is in ${g.currency}, and your file isn't.`, tone: "" };
    case "no_income": return { text: "No income is recorded this month, so I can't tell.", tone: "" };
    // A finished month can't be changed any more, so it is a comparison and not an alarm.
    case "over": return daysLeft ? { text: `${amount(g.left)} over the limit`, tone: "bad" } : { text: `This month was ${amount(g.left)} above it`, tone: "past" };
    case "missed": return { text: `This month was ${amount(g.left)} short of it`, tone: "past" };
    case "met": return { text: g.kind === "save" ? "Goal reached" : `Within the limit, ${amount(g.left)} to spare`, tone: "good" };
    default: break;
  }
  if (g.kind === "save") return { text: `${money(g.so_far, g.currency)} left so far, with ${daysLeft} days to go`, tone: "" };
  const pace = g.daily ? `${amount(g.daily)} a day for the ${daysLeft} days left` : `nothing left for the ${daysLeft} days to go`;
  return { text: `${amount(g.left)} left. That is ${pace}.`, tone: g.status === "close" ? "warn" : "" };
}

function Goals({ plan, goals, draft, onGoals }: { plan: PlanData; goals: Goal[]; draft: Goal | null; onGoals: (goals: Goal[]) => void }) {
  const [what, setWhat] = useState(draft ? goalKey(draft) : "all|");
  const [amount, setAmount] = useState(draft?.amount ?? "");
  const payees = plan.levers.filter((l) => l.kind === "payee");
  const choices: Pick<Goal, "kind" | "name">[] = [
    { kind: "all", name: "" }, { kind: "save", name: "" },
    ...plan.groups.map((name) => ({ kind: "group" as const, name })), ...payees.map(({ kind, name }) => ({ kind, name })),
  ];
  if (draft && !choices.some((c) => goalKey(c) === goalKey(draft))) choices.push(draft);
  const chosen = choices.find((c) => goalKey(c) === what) ?? choices[0];
  const value = Number(amount.replace(/,/g, ""));
  const valid = Number.isFinite(value) && value >= 0.01 && value < 1e12;

  function add() {
    const next: Goal = { ...chosen, amount: value.toFixed(2), currency: plan.currency };
    onGoals([...goals.filter((g) => goalKey(g) !== goalKey(next)), next]);
    setAmount("");
  }

  return (
    <Card title="Your goals" subtitle={plan.goals.length === 0 ? "A limit to stay under, or an amount to have left" : plan.days_left
      ? `${monthLabel(plan.month, true)} so far` : `How ${monthLabel(plan.month, true)} compares. Add a newer file to follow the month you are in.`}>
      {plan.goals.length > 0 && (
        <ul className="goals">
          {plan.goals.map((g) => {
            const words = goalWords(g, plan.days_left);
            return (
              <li key={goalKey(g)}>
                <div className="goal-head">
                  <b>{goalTitle(g)}</b>
                  <span className="goal-amount">{g.so_far !== null && <>{money(g.so_far, g.currency)} <span>of</span> </>}{money(g.amount, g.currency)}</span>
                  <button type="button" className="icon-button" title="Remove this goal" aria-label={`Remove the goal for ${goalTitle(g)}`}
                    onClick={() => onGoals(goals.filter((other) => goalKey(other) !== goalKey(g)))}><Icon.X size={14} /></button>
                </div>
                <div className={`goal-bar ${words.tone}`} aria-hidden="true"><span style={{ width: `${g.percent}%` }} /></div>
                <div className={words.tone && words.tone !== "past" ? `tone-${words.tone}` : "faint"}>{words.text}</div>
              </li>
            );
          })}
        </ul>
      )}
      <form className="goal-form" onSubmit={(e) => { e.preventDefault(); if (valid) add(); }}>
        <label className="field">{chosen.kind === "save" ? "Keep at least" : "Spend at most"}
          <input id="goal-amount" className="input" inputMode="decimal" placeholder={`Amount in ${plan.currency}`} value={amount} onChange={(e) => setAmount(e.target.value)} />
        </label>
        <label className="field">a month for
          <select className="select" value={goalKey(chosen)} onChange={(e) => setWhat(e.target.value)}>
            {choices.map((c) => <option key={goalKey(c)} value={goalKey(c)}>{goalTitle(c)}</option>)}
          </select>
        </label>
        <button type="submit" className="button button-primary" disabled={!valid}>Set goal</button>
      </form>
      <p className="card-sub goal-note">Goals are kept in this browser on your {DEVICE}, until you remove them.</p>
    </Card>
  );
}

function WhatIf({ plan, goals, onGoals }: { plan: PlanData; goals: Goal[]; onGoals: (goals: Goal[]) => void }) {
  const [cuts, setCuts] = useState<Record<string, number>>({});
  const [done, setDone] = useState(false);
  const cents = (l: Lever) => Math.round(Number(l.monthly) * 100);
  const saved = (l: Lever) => Math.round(cents(l) * (cuts[goalKey(l)] ?? 0) / 100);
  const total = plan.levers.reduce((sum, l) => sum + saved(l), 0);
  const show = (value: number) => money((value / 100).toFixed(2), plan.currency);

  function keep() {
    const limits: Goal[] = plan.levers.filter((l) => saved(l) > 0)
      .map((l) => ({ kind: l.kind, name: l.name, amount: ((cents(l) - saved(l)) / 100).toFixed(2), currency: plan.currency }));
    const keys = new Set(limits.map(goalKey));
    onGoals([...goals.filter((g) => !keys.has(goalKey(g))), ...limits]);
    setDone(true);
  }

  return (
    <Card title="What if you spent less?" subtitle={plan.basis}>
      {plan.levers.length > 0 && <>
        <div className="whatif-total" aria-live="polite">
          <div><span>You would keep</span><b>{show(total)}</b><span>a month</span></div>
          <div><span>Over a year</span><b>{show(total * 12)}</b><span>if every month is alike</span></div>
        </div>
        <ul className="levers">
          {plan.levers.map((l) => {
            const key = goalKey(l), cut = cuts[key] ?? 0;
            return (
              <li key={key}>
                <div className="lever-head"><b>{l.name}</b><span>{cut ? <>{show(cents(l) - saved(l))} <s>{show(cents(l))}</s></> : show(cents(l))}</span></div>
                <div className="lever-row">
                  <input type="range" min={0} max={90} step={5} value={cut} aria-label={`Spend less on ${l.name}`} aria-valuetext={`${cut}% less`}
                    style={{ "--cut": `${cut / 0.9}%` } as React.CSSProperties}
                    onChange={(e) => { setCuts({ ...cuts, [key]: Number(e.target.value) }); setDone(false); }} />
                  <span>{cut ? `${cut}% less` : "as now"}</span>
                </div>
              </li>
            );
          })}
        </ul>
        <div className="whatif-actions">
          <button type="button" className="button button-primary" disabled={!total || done} onClick={keep}>{done ? "Added to your goals" : "Make these my limits"}</button>
          {total > 0 && <button type="button" className="button button-ghost" onClick={() => { setCuts({}); setDone(false); }}>Reset</button>}
        </div>
        <p className="card-sub goal-note">Rent, utilities, health and other costs that are hard to change are left out.</p>
      </>}
    </Card>
  );
}

/** Goals for the month and what small changes would add up to. */
export function Plan({ dataset, month, goals, draft, onMonth, onGoals }: {
  dataset: Dataset; month: string; goals: Goal[]; draft: { id: number; goal: Goal } | null;
  onMonth: (month: string) => void; onGoals: (goals: Goal[]) => void;
}) {
  const [plan, setPlan] = useState<PlanData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    api.plan(month, goals)
      .then((next) => { if (!cancelled) { setPlan(next); setError(null); } })
      .catch((e: ApiError) => { if (!cancelled) setError(e.message); });
    return () => { cancelled = true; };
  }, [dataset, month, goals]);
  useEffect(() => { if (draft && plan) document.getElementById("goal-amount")?.focus(); }, [draft, plan === null]);

  return (
    <section className="board" aria-label="Plan">
      {dataset.months.length > 1 && <Months dataset={dataset} month={month} onMonth={onMonth} />}
      {error ? <div className="alert alert-bad" role="alert"><div className="alert-title"><Icon.Alert size={16} />Can't show your plan</div><p>{error}</p></div>
        : !plan ? <div className="skeleton" style={{ height: 320 }} /> : (
          <div className="sheet">
            <Goals key={draft?.id ?? 0} plan={plan} goals={goals} draft={draft?.goal ?? null} onGoals={onGoals} />
            <WhatIf key={dataset.source + dataset.transactions} plan={plan} goals={goals} onGoals={onGoals} />
          </div>
        )}
    </section>
  );
}
