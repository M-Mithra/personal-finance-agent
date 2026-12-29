import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { dayOfMonth, isBankReference, longDate, money, monthLabel, monthName, readable } from "../format";
import type { Dataset, Day, Expected, Goal, Outlook, Overview as OverviewData, Trust } from "../types";
import { HBars, MonthCalendar } from "./Charts";
import { Card, Icon, TrustChip } from "./ui";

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

/** Every month with what it cost; the line under each is that month against the highest one. */
export function Months({ dataset, month, onMonth }: { dataset: Dataset; month: string; onMonth: (month: string) => void }) {
  const chosen = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const button = chosen.current;
    if (button?.parentElement) button.parentElement.scrollLeft = button.offsetLeft - button.parentElement.clientWidth / 2;
  }, [month]);
  const totals = new Map(dataset.monthly_spending.map((m) => [m.month, m]));
  const most = Math.max(...dataset.monthly_spending.map((m) => Number(m.total)), 1);
  return (
    <nav className="months" aria-label="Month">
      {dataset.months.map((m) => {
        const spent = totals.get(m);
        return (
          <button type="button" key={m} ref={m === month ? chosen : undefined} aria-pressed={m === month} onClick={() => onMonth(m)}>
            <span>{monthLabel(m)}</span>
            <b>{spent ? money(spent.total, spent.currency) : "No spending"}</b>
            <i aria-hidden="true"><i style={{ width: `${(Number(spent?.total ?? 0) / most) * 100}%` }} /></i>
          </button>
        );
      })}
    </nav>
  );
}

/** What was paid on the day chosen in the calendar: a popup that points at its date. */
function DayPayments({ day, month, currency, onClose }: { day: Day; month: string; currency: string; onClose: () => void }) {
  const box = useRef<HTMLElement>(null);
  const [place, setPlace] = useState<{ left: number; top: number; tip: number; below: boolean } | null>(null);
  useLayoutEffect(() => {
    const popup = box.current;
    const calendar = popup?.parentElement;
    if (!popup || !calendar) return;
    const put = () => {
      const date = calendar.querySelector(".day[aria-expanded=true] i")?.getBoundingClientRect();
      if (!date) return;
      const around = calendar.getBoundingClientRect();
      const bar = document.querySelector(".topbar")?.getBoundingClientRect().bottom ?? 0;
      const below = date.top - popup.offsetHeight - 12 < bar + 6; // no room above the date
      const middle = date.left + date.width / 2 - around.left;
      const left = Math.min(Math.max(middle - popup.offsetWidth / 2, -14), around.width - popup.offsetWidth + 14);
      setPlace({ left, tip: middle - left, below,
        top: below ? date.bottom - around.top + 12 : date.top - around.top - popup.offsetHeight - 12 });
    };
    put();
    const observer = new ResizeObserver(put);
    observer.observe(calendar);
    return () => observer.disconnect();
  }, [day.day]);
  useEffect(() => {
    const press = (e: PointerEvent) => {
      if (!(e.target as Element).closest(".day-popup, .day")) onClose();
    };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("pointerdown", press);
    document.addEventListener("keydown", key);
    return () => { document.removeEventListener("pointerdown", press); document.removeEventListener("keydown", key); };
  }, [onClose]);
  const payments = day.payments ?? [];
  return (
    <section className={`day-popup${place?.below ? " below" : ""}`} ref={box} key={day.day}
      style={place ? { left: place.left, top: place.top, "--tip": `${place.tip}px` } as CSSProperties : { visibility: "hidden" }} aria-label={`Payments on ${dayOfMonth(month, day.day)}`} aria-live="polite">
      <header>
        <h2>{dayOfMonth(month, day.day)}</h2>
        <span className="muted">{day.count > 0 ? `${money(day.total, currency)} in ${day.count} payment${day.count === 1 ? "" : "s"}` : "Not counted as spending"}</span>
        <button type="button" className="day-close" aria-label="Close" onClick={onClose}><Icon.X size={14} /></button>
      </header>
      <ul key={day.day}>
        {payments.map((p) => {
          const detail = [p.moved ? "To your own account, not counted" : p.category,
            p.merchant && p.merchant !== p.description && !isBankReference(p.description) ? p.description : null].filter(Boolean).join(" · ");
          return (
            <li key={p.id} className={p.moved ? "moved" : undefined}>
              <span className="desc">{p.merchant ?? p.description}{detail && <span className="sub">{detail}</span>}</span>
              <b>{money(p.amount, currency)}</b>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Month({ data, month, loading, day, onOpen }: {
  data: OverviewData | null; month: string; loading: boolean; day: Day | null; onOpen: (day: number | null) => void;
}) {
  const close = () => onOpen(null);
  const moved = data?.transfers;
  const biggest = data?.largest.items[0];
  const onlyIn = data ? isOnlyIn(data) : false;
  const payer = data?.received?.payers[0];
  return (
    <section className="month kpi-hero" aria-busy={loading}>
      <div className="month-words">
        <h1 className="month-title">{monthLabel(month, true)}</h1>
        <div className="kpi-value">{data ? money(onlyIn ? data.income : data.summary.total, data.currency) : <span className="skeleton month-skeleton" />}</div>
        {data && (onlyIn
          ? <p className="story"><b>Money in.</b> {payer && data.received!.payers.length > 1 ? <>Most came from <b>{payer.name}</b>. </> : payer && <>All of it came from <b>{payer.name}</b>. </>}Nothing was spent.</p>
          : <Story data={data} />)}
        {data && (
          <dl className="month-facts">
            {onlyIn ? <>
              <div><dt>Payments received</dt><dd>{data.received!.count}</dd></div>
              <div><dt>Spent</dt><dd>{money(data.summary.total, data.currency)}</dd></div>
            </> : <>
              <div><dt>Money in</dt><dd>{money(data.income, data.currency)}</dd></div>
              <div><dt>Payments made</dt><dd>{data.summary.count}</dd></div>
            </>}
            {biggest && <div><dt>Biggest payment<span>{biggest.merchant ?? biggest.description}</span></dt><dd>{money(biggest.amount, data.currency)}</dd></div>}
            {moved && moved.count > 0 && (
              <div><dt>Moved to your own accounts<span>Not counted as spending</span></dt><dd>{money(moved.total, data.currency)}</dd></div>
            )}
          </dl>
        )}
      </div>
      {data?.days && <MonthCalendar key={month} days={data.days} month={month} currency={data.currency} open={day?.day ?? null} onOpen={onOpen}
        popup={day && <DayPayments day={day} month={month} currency={data.currency} onClose={close} />} />}
    </section>
  );
}

/** Reads text with a voice that is on the device, so nothing is sent anywhere. Hidden when there is none. */
function ReadAloud({ text }: { text: string }) {
  const [voice, setVoice] = useState<SpeechSynthesisVoice | null>(null);
  const [on, setOn] = useState(false);
  useEffect(() => {
    const synth = window.speechSynthesis;
    if (!synth) return;
    const pick = () => {
      const local = synth.getVoices().filter((v) => v.localService && v.lang.toLowerCase().startsWith("en"));
      setVoice(local.find((v) => v.lang === navigator.language) ?? local.find((v) => v.default) ?? local[0] ?? null);
    };
    pick();
    synth.addEventListener?.("voiceschanged", pick);
    return () => { synth.removeEventListener?.("voiceschanged", pick); synth.cancel(); };
  }, []);
  if (!voice) return null;
  function toggle() {
    window.speechSynthesis.cancel();
    if (on) return setOn(false);
    const speech = new SpeechSynthesisUtterance(text);
    speech.voice = voice;
    speech.lang = voice!.lang;
    speech.onend = speech.onerror = () => setOn(false);
    setOn(true);
    window.speechSynthesis.speak(speech);
  }
  return (
    <button type="button" className="button button-small" onClick={toggle} aria-pressed={on}>
      {on ? <Icon.Stop size={14} /> : <Icon.Sound size={14} />}{on ? "Stop" : "Listen"}
    </button>
  );
}

/** The latest month told in a few sentences, one thing to do, and what else stands out. */
function MonthStory({ dataset, goalCount, onAsk, onGoal, onPlan }: { dataset: Dataset; goalCount: number; onPlan: () => void; onAsk: (question: string) => void; onGoal: (goal: Pick<Goal, "kind" | "name">) => void }) {
  const [all, setAll] = useState(false);
  const story = dataset.story ?? null;
  const notices = (dataset.notices ?? []).filter((n) => !story || n.kind !== "change");
  if (!story && !notices.length) return null;
  const more = notices.length - 2;
  const lines = story?.lines.map(readable) ?? [];
  // With goals already set, being told to set one is stale advice.
  const tracked = story?.todo?.goal?.kind === "all" && goalCount > 0;
  const todo = tracked ? { text: goalCount === 1 ? "See how your goal is going." : `See how your ${goalCount} goals are going.`, goal: null } : story?.todo ?? null;
  return (
    <Card title={story ? `Your ${monthName(story.month)} in short` : "Worth a look"}
      action={story && <ReadAloud text={[...lines, ...(todo ? [readable(todo.text)] : [])].join(" ")} />}>
      {lines.length > 0 && <p className="month-story">{lines.join(" ")}</p>}
      {todo && (
        <div className="todo">
          <div><span>One thing to do</span><p>{readable(todo.text)}</p></div>
          {todo.goal && <button type="button" className="button" onClick={() => onGoal(todo.goal!)}>Set a goal</button>}
          {tracked && <button type="button" className="button" onClick={onPlan}>Open plan</button>}
        </div>
      )}
      {notices.length > 0 && <ul className="notices">
        {(all ? notices : notices.slice(0, 2)).map((n, i) => {
          const words = <span><b>{readable(n.title)}</b><span>{readable(n.detail)}</span></span>;
          return <li key={i}>{n.question
            ? <button type="button" onClick={() => onAsk(n.question!)} title={`Ask: ${n.question}`}>{words}<Icon.Send size={14} /></button>
            : <div>{words}</div>}</li>;
        })}
      </ul>}
      {more > 0 && !all && <button type="button" className="link-button notices-more" onClick={() => setAll(true)}>Show {more} more</button>}
    </Card>
  );
}

function ExpectedRows({ items, currency }: { items: Expected[]; currency: string }) {
  return (
    <ul className="expected">
      {items.map((e) => (
        <li key={`${e.payee}|${e.date}|${e.amount}`}>
          <span><b>{e.payee}</b><span className="sub">
            {e.late ? `Expected around ${longDate(e.date)}, not in your file` : `Around ${longDate(e.date)}`}{!e.confirmed && ", seen only twice so far"}
          </span></span>
          <span className="expected-amount">{money(e.amount, currency)}</span>
        </li>
      ))}
    </ul>
  );
}

/** What has repeated monthly and should come again, and an estimate for a month under way. */
function Ahead({ outlook }: { outlook: Outlook }) {
  const { currency, estimate } = outlook;
  return (
    <Card title="What to expect next" subtitle={`Your file ends on ${longDate(outlook.data_end)}. This goes by what repeated so far.`}>
      {estimate && (
        <p className="estimate">
          About <b>{money(estimate.total, currency)}</b> spent by the end of {monthLabel(estimate.month, true)}. This is an estimate:
          {" "}{money(estimate.spent, currency)} spent so far, {money(estimate.regular, currency)} in regular payments still expected and
          {" "}{money(estimate.everyday, currency)} for everyday spending in the {estimate.days_left} days left.
        </p>
      )}
      <div className={outlook.bills.length > 0 && outlook.income.length > 0 ? "grid-2" : undefined}>
        {outlook.bills.length > 0 && <div><h3 className="expected-title">Going out</h3><ExpectedRows items={outlook.bills} currency={currency} /></div>}
        {outlook.income.length > 0 && <div><h3 className="expected-title">Coming in</h3><ExpectedRows items={outlook.income} currency={currency} /></div>}
      </div>
    </Card>
  );
}

/** A month with money coming in and nothing spent, common for a savings account. */
function isOnlyIn(data: OverviewData): boolean {
  return data.summary.count === 0 && (data.received?.count ?? 0) > 0;
}

function People({ items, currency, lit, groups = [], mine, onGroup }: {
  items: OverviewData["merchants"]["items"]; currency?: string | null; lit?: Set<string>; groups?: string[]; mine?: string[]; onGroup?: Sort;
}) {
  return (
    <ol className="rank-list">
      {items.map((m, i) => (
        <li key={m.name} className={lit?.has(m.name) ? "lit" : undefined}>
          <span className="rank">{i + 1}</span>
          <span className="rank-name" title={m.name}>{m.name}<span className="faint"> · {m.count}</span>
            {onGroup && m.category && groups.length > 0 && <GroupPick payee={m.name} group={m.category} groups={groups} mine={mine?.includes(m.name)} onGroup={onGroup} />}</span>
          <span className="num">{money(m.total, currency)}</span>
        </li>
      ))}
    </ol>
  );
}

function Payments({ items, currency, who, lit }: { items: OverviewData["largest"]["items"]; currency?: string | null; who: string; lit?: Set<string> }) {
  return (
    <table className="table">
      <thead><tr><th>Date</th><th>{who}</th><th className="right">Amount</th></tr></thead>
      <tbody>{items.map((e) => (
        <tr key={e.id} className={lit?.has(e.id) ? "lit" : undefined}>
          <td className="muted" style={{ whiteSpace: "nowrap", paddingRight: 12 }}>{longDate(e.date)}</td>
          <td title={e.description}><span className="desc">{e.merchant ?? e.description}</span><span className="sub">{[e.category, e.merchant && e.merchant !== e.description && !isBankReference(e.description) ? e.description : null].filter(Boolean).join(" · ")}</span></td>
          <td className="right">{money(e.amount, currency)}</td>
        </tr>
      ))}</tbody>
    </table>
  );
}

type Sort = (payee: string, group: string | null) => Promise<void>;

/** The group of a payee, which the user can set or change. */
function GroupPick({ payee, group, groups, mine = false, onGroup }: { payee: string; group?: string | null; groups: string[]; mine?: boolean; onGroup: Sort }) {
  const [state, setState] = useState<"idle" | "busy" | "failed">("idle");
  async function choose(value: string) {
    setState("busy");
    try {
      await onGroup(payee, value === "auto" ? null : value);
      setState("idle");
    } catch {
      setState("failed");
    }
  }
  return (
    <span className="group-pick">
      <select value={group ?? ""} disabled={state === "busy"} aria-label={`Group for ${payee}`} onChange={(e) => void choose(e.target.value)}>
        {!group && <option value="" disabled>Choose a group</option>}
        {groups.map((g) => <option key={g}>{g}</option>)}
        {mine && <option value="auto">Undo my choice</option>}
      </select>
      {state === "failed" && <span className="tone-warn" role="alert">Couldn't save</span>}
    </span>
  );
}

/** Payees the rules don't know: the user sorts them, the tool never guesses. */
function Unsorted({ items, groups, currency, onGroup }: {
  items: { name: string; total: string; count: number }[]; groups: string[]; currency?: string | null; onGroup: Sort;
}) {
  const [all, setAll] = useState(false);
  const more = items.length - 4;
  return (
    <div className="unsorted">
      <h3>Not sorted yet</h3>
      <p className="card-sub">I don't know these. Choose a group once and it applies to every payment to that name.</p>
      <ul>
        {(all ? items : items.slice(0, 4)).map((m) => (
          <li key={m.name}>
            <span className="desc" title={m.name}>{m.name}<span className="sub">{money(m.total, currency)}{m.count > 1 ? ` in ${m.count} payments` : ""}</span></span>
            <GroupPick payee={m.name} groups={groups} onGroup={onGroup} />
          </li>
        ))}
      </ul>
      {more > 0 && !all && <button type="button" className="link-button notices-more" onClick={() => setAll(true)}>Show {more} more</button>}
    </div>
  );
}

/** One line for the whole page; a card speaks up only if its own check did not pass. */
function Checked({ data }: { data: OverviewData }) {
  const all = [data.summary, data.categories, data.merchants, data.largest].every((part) => part.trust === "verified")
    && (!data.comparison || data.comparison.trust === "verified");
  if (!all || data.summary.count === 0) return null;
  return <p className="checked-line"><Icon.Check size={14} strokeWidth={2.6} />Every spending total here was calculated twice, in two different ways, and matched.</p>;
}

function Doubt({ trust }: { trust?: Trust }) {
  return trust && trust !== "verified" ? <TrustChip trust={trust} /> : null;
}

export function Overview({ dataset, month, data, loading, onMonth, goalCount, onAsk, onGoal, onPlan, onGroup }: {
  dataset: Dataset;
  month: string;
  data: OverviewData | null;
  loading: boolean;
  onMonth: (month: string) => void;
  onAsk: (question: string) => void;
  goalCount: number;
  onGoal: (goal: Pick<Goal, "kind" | "name">) => void;
  onPlan: () => void;
  onGroup: Sort;
}) {
  const [categoryTable, setCategoryTable] = useState(false);
  const currency = data?.currency ?? dataset.currency;
  const [chosen, setChosen] = useState<{ month: string; day: number } | null>(null);
  const day = chosen?.month === month ? data?.days?.find((d) => d.day === chosen.day) ?? null : null;
  const paid = new Set(day?.payments?.filter((p) => !p.moved).flatMap((p) => [p.id, p.merchant ?? p.description]));
  const groups = dataset.groups ?? [];
  const unsorted = groups.length > 0 ? data?.unsorted ?? [] : [];
  const named = !data || data.categories.items.length > 0 || unsorted.length > 0;
  const spent = !data || data.summary.count > 0;
  const payerList = data?.received?.payers ?? [];

  return (
    <section className="board" aria-label="Overview" aria-busy={loading}>
      {dataset.months.length > 1 && <Months dataset={dataset} month={month} onMonth={onMonth} />}
      <div className="sheet">
      {month === dataset.months[dataset.months.length - 1] && <MonthStory key={`${dataset.source}|${dataset.transactions}`} dataset={dataset} goalCount={goalCount} onAsk={onAsk} onGoal={onGoal} onPlan={onPlan} />}
      <Month data={data} month={month} loading={loading} day={day}
        onOpen={(next) => setChosen(next === null ? null : { month, day: next })} />
      {data && data.summary.trust !== "verified" && <TrustChip trust={data.summary.trust} />}

      {dataset.outlook && month === dataset.months[dataset.months.length - 1] && <Ahead outlook={dataset.outlook} />}

      {spent && <><div className={named ? "grid-2" : undefined}>
        {named && <Card title="Where it went"
          action={<span style={{ display: "flex", gap: 6, alignItems: "center" }}>
            <Doubt trust={data?.categories.trust} />{data && data.categories.items.length > 0 && <ViewToggle table={categoryTable} onChange={setCategoryTable} />}
          </span>}>
          {!data ? <div className="skeleton" style={{ height: 180 }} /> : categoryTable ? (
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
          {data && unsorted.length > 0 && <Unsorted key={month} items={unsorted} groups={groups} currency={currency} onGroup={onGroup} />}
          {data && groups.length === 0 && data.categories.items.length > 0 && Number(data.categories.uncategorized) > 0 && (
            <p className="card-sub" style={{ marginTop: 10 }}>{money(data.categories.uncategorized, currency)} has no category.</p>
          )}
        </Card>}

        <Card title="Who you paid" action={<Doubt trust={data?.merchants.trust} />}>
          {!data ? <div className="skeleton" style={{ height: 180 }} /> : (
            <People items={data.merchants.items} currency={currency} lit={paid} groups={dataset.groups} mine={dataset.sorted_by_user} onGroup={onGroup} />
          )}
        </Card>
      </div>

      <Card title="Biggest payments" action={<Doubt trust={data?.largest.trust} />}>
        {!data ? <div className="skeleton" style={{ height: 160 }} /> : (
          <Payments items={data.largest.items} currency={currency} who="Paid to" lit={paid} />
        )}
      </Card></>}
      {payerList.length > 0 && <Card title="Who paid you"><People items={payerList} currency={currency} /></Card>}
      {!spent && data!.received && data!.received.count > 1 && (
        <Card title="Biggest amounts received"><Payments items={data!.received.largest} currency={currency} who="From" /></Card>
      )}
      {!spent && payerList.length === 0 && <p className="card-sub">Nothing was spent or received this month.</p>}
      </div>
      {data && <Checked data={data} />}
      {dataset.notices?.length === 0 && <p className="card-sub">I also looked for double charges, price rises and unusual payments. Nothing stood out.</p>}
      {!named && spent && <p className="card-sub">This file has no spending categories. {dataset.kind === "statement" && "Bank statements leave them out. "}A CSV with a category column adds them here.</p>}
      {data?.mixed_currencies && (
        <p className="card-sub">Your data has more than one currency; this view shows {currency} only. Totals are never added across currencies.</p>
      )}
    </section>
  );
}
