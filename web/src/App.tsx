import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { ApiError, api } from "./api";
import { AskPanel } from "./components/AskPanel";
import { DataPanel } from "./components/DataPanel";
import { Overview } from "./components/Overview";
import { Plan, goalKey } from "./components/Plan";
import { TaxBoard, TaxEmpty } from "./components/TaxBoard";
import { TaxInputsPanel } from "./components/TaxInputs";
import { Icon, Segmented } from "./components/ui";
import { DEVICE, ONLINE } from "./where";
import type { Dataset, Goal, Health, Overview as OverviewData, TaxInputs, TaxPack, TaxResult } from "./types";

type View = "spending" | "plan" | "tax";
const asView = (value: string | null): View => (value === "tax" || value === "plan" ? value : "spending");

const GOAL_KINDS = new Set(["all", "group", "payee", "save"]);

/** Goals stay in this browser; the file itself is never stored. */
function useGoals() {
  const [goals, setGoals] = useState<Goal[]>(() => {
    try {
      const saved: unknown = JSON.parse(localStorage.getItem("pfa-goals") ?? "[]");
      return Array.isArray(saved) ? saved.filter((g) => GOAL_KINDS.has(g?.kind) && typeof g.name === "string" && Number(g.amount) > 0 && /^[A-Z]{3}$/.test(g.currency)).slice(0, 20) : [];
    } catch { return []; }
  });
  const change = useCallback((next: Goal[]) => {
    const kept = next.slice(-20);
    setGoals(kept);
    try {
      if (kept.length) localStorage.setItem("pfa-goals", JSON.stringify(kept));
      else localStorage.removeItem("pfa-goals");
    } catch { /* storage unavailable: kept until the page closes */ }
  }, []);
  return [goals, change] as const;
}

const CURRENCY_JURISDICTION: Record<string, string> = { INR: "IN", USD: "US", GBP: "UK", AUD: "AU" };

function latestYear(packs: TaxPack[], jurisdiction: string): string | undefined {
  // The return being filed now is for the latest year that has ended.
  const today = new Date().toISOString().slice(0, 10);
  const ended = packs.filter((p) => p.jurisdiction === jurisdiction && p.period[1] < today);
  const pool = ended.length ? ended : packs.filter((p) => p.jurisdiction === jurisdiction);
  return pool.sort((a, b) => a.period[1].localeCompare(b.period[1])).pop()?.tax_year;
}

type Theme = "system" | "light" | "dark";

function readTheme(): Theme {
  const requested = new URLSearchParams(window.location.search).get("theme");
  if (requested === "light" || requested === "dark") return requested;
  try {
    const value = localStorage.getItem("pfa-theme");
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system";
  }
}

function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(readTheme);
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
    try { localStorage.setItem("pfa-theme", theme); } catch { /* storage unavailable */ }
  }, [theme]);
  const next: Theme = theme === "system" ? "light" : theme === "light" ? "dark" : "system";
  const I = theme === "light" ? Icon.Sun : theme === "dark" ? Icon.Moon : Icon.Monitor;
  return (
    <button type="button" className="icon-button" onClick={() => setTheme(next)}
      aria-label={`Theme: ${theme}. Switch to ${next}.`} title={`Theme: ${theme}`}>
      <I size={16} />
    </button>
  );
}

const ASK_MIN = 340;
const askMax = () => Math.max(ASK_MIN, Math.min(820, window.innerWidth - 660));

/** Width of the chat, set by dragging its left edge (or with the arrow keys) and remembered. */
function useAskWidth() {
  const [width, setWidth] = useState<number | null>(() => {
    try { return Number(localStorage.getItem("pfa-ask-width")) || null; } catch { return null; }
  });
  const change = useCallback((next: number | null) => {
    const value = next === null ? null : Math.round(Math.min(Math.max(next, ASK_MIN), askMax()));
    setWidth(value);
    try {
      if (value === null) localStorage.removeItem("pfa-ask-width");
      else localStorage.setItem("pfa-ask-width", String(value));
    } catch { /* storage unavailable */ }
  }, []);
  return [width, change] as const;
}

function AskResizer({ onWidth }: { onWidth: (width: number | null) => void }) {
  const current = (el: HTMLElement) => el.parentElement!.getBoundingClientRect();
  return (
    <div className="ask-resizer" role="separator" aria-orientation="vertical" aria-label="Chat width" tabIndex={0}
      title="Drag to resize the chat. Double-click to reset."
      onPointerDown={(e) => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); }}
      onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) onWidth(current(e.currentTarget).right - e.clientX); }}
      onDoubleClick={() => onWidth(null)}
      onKeyDown={(e) => {
        const step = e.key === "ArrowLeft" ? 32 : e.key === "ArrowRight" ? -32 : 0;
        if (step) { e.preventDefault(); onWidth(current(e.currentTarget).width + step); }
      }} />
  );
}

const NARROW = "(max-width: 1280px)"; // same width as in styles.css

/** On narrow screens the chat is a sheet over the page, opened from a bar that is always in view. */
function useAskSheet(openAtStart: boolean) {
  const [narrow, setNarrow] = useState(() => window.matchMedia(NARROW).matches);
  const [wanted, setWanted] = useState(openAtStart);
  const column = useRef<HTMLDivElement>(null);
  const bar = useRef<HTMLButtonElement>(null);
  const open = narrow && wanted;

  useEffect(() => {
    const query = window.matchMedia(NARROW);
    const change = () => setNarrow(query.matches);
    query.addEventListener("change", change);
    return () => query.removeEventListener("change", change);
  }, []);

  useEffect(() => {
    const back = () => setWanted(false); // the phone's Back button closes the chat, not the page
    window.addEventListener("popstate", back);
    return () => window.removeEventListener("popstate", back);
  }, []);

  const show = useCallback(() => {
    window.history.pushState({ ask: true }, "");
    setWanted(true);
  }, []);
  const hide = useCallback(() => {
    if (window.history.state?.ask) window.history.back();
    else setWanted(false);
  }, []);

  useEffect(() => {
    const sheet = column.current;
    if (!open || !sheet) return;
    const behind = document.querySelectorAll(".topbar, .rail, .board, .ask-bar");
    behind.forEach((el) => el.setAttribute("inert", ""));
    document.body.style.overflow = "hidden";
    sheet.querySelector<HTMLElement>(".ask-close")?.focus({ preventScroll: true });
    // Keep the question box above the on-screen keyboard, which covers fixed elements on iPhones.
    const view = window.visualViewport;
    const fit = () => {
      if (!view) return;
      sheet.style.setProperty("--keyboard", `${Math.max(0, window.innerHeight - view.height - view.offsetTop)}px`);
      sheet.style.setProperty("--visible", `${view.height}px`);
    };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") hide(); };
    fit();
    view?.addEventListener("resize", fit);
    view?.addEventListener("scroll", fit);
    window.addEventListener("keydown", escape);
    return () => {
      view?.removeEventListener("resize", fit);
      view?.removeEventListener("scroll", fit);
      window.removeEventListener("keydown", escape);
      behind.forEach((el) => el.removeAttribute("inert"));
      document.body.style.overflow = "";
      bar.current?.focus({ preventScroll: true });
    };
  }, [open, hide]);

  return { open, show, hide, column, bar };
}

export function App() {
  const [askWidth, setAskWidth] = useAskWidth();
  const params = new URLSearchParams(window.location.search);
  const sheet = useAskSheet(params.has("q"));
  const [request, setRequest] = useState<{ id: number; question: string } | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [dataset, setDataset] = useState<Dataset | null>(null);
  const [month, setMonth] = useState<string | null>(params.get("month"));
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [loading, setLoading] = useState(false);
  const [fatal, setFatal] = useState<string | null>(null);
  const [view, setView] = useState<View>(asView(params.get("view")));
  const [goals, setGoals] = useGoals();
  const [draft, setDraft] = useState<{ id: number; goal: Goal } | null>(null);
  const [packs, setPacks] = useState<TaxPack[]>([]);
  const [taxInputs, setTaxInputs] = useState<TaxInputs | null>(null);
  const [taxResult, setTaxResult] = useState<TaxResult | null>(null);
  const [taxBusy, setTaxBusy] = useState(false);
  const [taxError, setTaxError] = useState<string | null>(null);
  const [taxDirty, setTaxDirty] = useState(false);

  const adopt = useCallback((next: Dataset) => {
    setDataset(next);
    setMonth((current) => (current && next.months.includes(current) ? current : next.months[next.months.length - 1] ?? null));
  }, []);

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ version: "?", providers: [] }));
    api.dataset().then(adopt).catch((e: ApiError) => setFatal(e.message));
  }, [adopt]);

  const computeTax = useCallback(async (inputs: TaxInputs) => {
    setTaxBusy(true);
    setTaxError(null);
    try {
      setTaxResult(await api.taxReport(inputs));
    } catch (e) {
      setTaxError((e as ApiError).message);
    } finally {
      setTaxBusy(false);
    }
  }, []);

  const starter = useCallback(async (jurisdiction: string, available: TaxPack[]) => {
    let profile: Record<string, unknown>;
    try {
      profile = await api.taxStarter(jurisdiction);
    } catch {
      profile = { jurisdiction, salary: { gross: 0, tax_withheld: 0 } }; // countries without a starter
    }
    const year = latestYear(available, jurisdiction);
    if (year) profile.tax_year = year;
    return profile;
  }, []);

  // Tax tab: load packs and any inputs the server was started with (serve --profile).
  useEffect(() => {
    if (view !== "tax" || packs.length || !dataset) return;
    void (async () => {
      try {
        const [available, saved] = await Promise.all([api.taxPacks(), api.taxInputs()]);
        setPacks(available);
        if (saved) {
          setTaxInputs(saved);
          void computeTax(saved);
        } else {
          const jurisdiction = CURRENCY_JURISDICTION[dataset.currency ?? ""] ?? "IN";
          setTaxInputs({ profile: await starter(jurisdiction, available), reported_csv: "", today: null });
        }
      } catch (e) {
        setTaxError((e as ApiError).message);
      }
    })();
  }, [view, packs.length, dataset, computeTax, starter]);

  useEffect(() => {
    const url = new URL(window.location.href);
    if (view !== "spending") url.searchParams.set("view", view);
    else url.searchParams.delete("view");
    window.history.replaceState(window.history.state, "", url);
  }, [view]);

  async function loadTaxSample() {
    setTaxBusy(true);
    setTaxError(null);
    try {
      const { dataset: sample, inputs } = await api.taxSample();
      adopt(sample);
      setTaxInputs(inputs);
      setTaxDirty(false);
      await computeTax(inputs);
    } catch (e) {
      setTaxError((e as ApiError).message);
      setTaxBusy(false);
    }
  }

  async function newProfile(jurisdiction: string) {
    if (taxDirty && !window.confirm(`Replace your profile with a blank ${jurisdiction} profile?`)) return;
    setTaxInputs({ profile: await starter(jurisdiction, packs), reported_csv: "", today: taxInputs?.today ?? null });
    setTaxResult(null);
    setTaxError(null);
    setTaxDirty(false);
  }

  useEffect(() => {
    if (!month || !dataset) return;
    let cancelled = false;
    setLoading(true);
    api.overview(month)
      .then((data) => { if (!cancelled) setOverview(data); })
      .catch(() => { if (!cancelled) setOverview(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [month, dataset]);

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark"><Icon.Shield size={18} /></span>
          <div>
            <div className="brand-name">Personal Finance Agent</div>
            <div className="brand-tag">Runs on your {DEVICE}</div>
          </div>
        </div>
        <Segmented label="View" value={view} onChange={setView}
          options={[{ value: "spending", label: "Spending" }, { value: "plan", label: "Plan" }, { value: "tax", label: "Tax" }]} />
        <div className="topbar-spacer" />
        {health && <span className="faint" style={{ fontSize: 12 }}>v{health.version}</span>}
        <ThemeToggle />
      </header>

      {fatal ? (
        <main className="layout" style={{ gridTemplateColumns: "minmax(0, 640px)", justifyContent: "center" }}>
          <div className="alert alert-bad" role="alert"><div className="alert-title"><Icon.Alert size={16} />Can't load</div><p>{fatal}</p></div>
        </main>
      ) : (
        <main className={`layout${view === "plan" ? " layout-plan" : ""}`} style={askWidth ? { "--ask-width": `${askWidth}px` } as CSSProperties : undefined}>
          {view === "tax" ? (
            taxInputs ? (
              <TaxInputsPanel packs={packs} dataset={dataset} inputs={taxInputs} busy={taxBusy} error={taxError}
                onChange={(next) => { setTaxInputs(next); setTaxDirty(true); }}
                onStarter={(j) => void newProfile(j)} onSample={() => void loadTaxSample()}
                onCompute={() => void computeTax(taxInputs)} />
            ) : (
              <aside className="rail">{taxError
                ? <div className="alert alert-bad" role="alert"><p>{taxError}</p></div>
                : <div className="skeleton" style={{ height: 420 }} />}</aside>
            )
          ) : <DataPanel dataset={dataset} onLoaded={adopt} />}
          {view === "tax" ? (
            taxResult ? <TaxBoard result={taxResult} /> : <TaxEmpty onSample={() => void loadTaxSample()} busy={taxBusy} />
          ) : view === "plan" && dataset && month ? (
            <Plan dataset={dataset} month={month} goals={goals} draft={draft} onMonth={setMonth} onGoals={setGoals} />
          ) : dataset && month ? (
            <Overview dataset={dataset} month={month} data={overview?.month === month ? overview : null}
              loading={loading} onMonth={setMonth}
              goalCount={goals.length} onPlan={() => { setView("plan"); window.scrollTo(0, 0); }}
              onGoal={(goal) => {
                setDraft((d) => ({ id: (d?.id ?? 0) + 1, goal: { ...goal, amount: "", currency: dataset.currency ?? "" } }));
                setView("plan");
                window.scrollTo(0, 0);
              }}
              onGroup={async (payee, group) => adopt(await api.group(payee, group))}
              onAsk={(question) => { setRequest((r) => ({ id: (r?.id ?? 0) + 1, question })); if (window.matchMedia(NARROW).matches) sheet.show(); }} />
          ) : (
            <section className="board">
              {ONLINE && <p className="starting" role="status">Getting things ready. The first visit can take a little while.</p>}
              <div className="skeleton" style={{ height: 40, width: 220 }} />
              <div className="skeleton" style={{ height: 120 }} />
              <div className="skeleton" style={{ height: 240 }} />
            </section>
          )}
          <button type="button" className="ask-bar" ref={sheet.bar} onClick={sheet.show} aria-haspopup="dialog">
            <span>{view === "tax" ? "Ask about your taxes" : "Ask about your money"}</span>
            <span className="ask-bar-go"><Icon.Send size={16} /></span>
          </button>
          {sheet.open && <div className="ask-shade" onClick={sheet.hide} />}
          <div className={`ask-column${sheet.open ? " ask-open" : ""}`} ref={sheet.column}
            {...(sheet.open ? { role: "dialog", "aria-modal": true, "aria-label": "Ask" } : {})}>
            <AskResizer onWidth={setAskWidth} />
            <AskPanel goals={goals} onGoal={(goal) => setGoals([...goals.filter((g) => goalKey(g) !== goalKey(goal)), goal])}
              onClose={sheet.hide} dataset={dataset} providers={health?.providers ?? []} initialQuestion={params.get("q")} request={request}
              mode={view === "tax" ? "tax" : "spending"} taxReady={Boolean(taxResult)} jurisdiction={taxResult?.report.pack.jurisdiction ?? null} />
          </div>
        </main>
      )}
    </>
  );
}
