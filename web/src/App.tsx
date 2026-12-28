import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "./api";
import { AskPanel } from "./components/AskPanel";
import { DataPanel } from "./components/DataPanel";
import { Overview } from "./components/Overview";
import { Icon } from "./components/ui";
import type { Dataset, Health, Overview as OverviewData } from "./types";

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

export function App() {
  const params = new URLSearchParams(window.location.search);
  const [health, setHealth] = useState<Health | null>(null);
  const [dataset, setDataset] = useState<Dataset | null>(null);
  const [month, setMonth] = useState<string | null>(params.get("month"));
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [loading, setLoading] = useState(false);
  const [fatal, setFatal] = useState<string | null>(null);

  const adopt = useCallback((next: Dataset) => {
    setDataset(next);
    setMonth((current) => (current && next.months.includes(current) ? current : next.months[next.months.length - 1] ?? null));
  }, []);

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ version: "?", providers: [] }));
    api.dataset().then(adopt).catch((e: ApiError) => setFatal(e.message));
  }, [adopt]);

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
            <div className="brand-tag">Answers you can verify · runs on your computer</div>
          </div>
        </div>
        <div className="topbar-spacer" />
        {health && <span className="faint" style={{ fontSize: 12 }}>v{health.version}</span>}
        <ThemeToggle />
      </header>

      {fatal ? (
        <main className="layout" style={{ gridTemplateColumns: "minmax(0, 640px)", justifyContent: "center" }}>
          <div className="alert alert-bad" role="alert"><div className="alert-title"><Icon.Alert size={16} />Can't load</div><p>{fatal}</p></div>
        </main>
      ) : (
        <main className="layout">
          <DataPanel dataset={dataset} onLoaded={adopt} />
          {dataset && month ? (
            <Overview dataset={dataset} month={month} data={overview?.month === month ? overview : null}
              loading={loading} onMonth={setMonth} />
          ) : (
            <section className="board">
              <div className="skeleton" style={{ height: 40, width: 220 }} />
              <div className="skeleton" style={{ height: 120 }} />
              <div className="skeleton" style={{ height: 240 }} />
            </section>
          )}
          <div className="ask-column">
            <AskPanel dataset={dataset} providers={health?.providers ?? []} initialQuestion={params.get("q")} />
          </div>
        </main>
      )}
    </>
  );
}
