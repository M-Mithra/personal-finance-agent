import { useEffect, useMemo, useRef, useState } from "react";
import { DEVICE } from "../where";
import type { Dataset, TaxInputs as Inputs, TaxPack, TaxProfile } from "../types";
import { Card, Icon, Segmented } from "./ui";

type FieldType = "money" | "int" | "bool" | "select";
interface Field { path: string; label: string; type: FieldType; options?: { value: string; label: string }[]; hint?: string; bank?: boolean }

const COMMON: Field[] = [
  { path: "age", label: "Age", type: "int" },
  { path: "salary.gross", label: "Gross salary", type: "money", hint: "Form 16 / W-2 / P60, before tax" },
  { path: "salary.tax_withheld", label: "Tax withheld from salary", type: "money" },
];

const BY_JURISDICTION: Record<string, Field[]> = {
  IN: [
    { path: "regime", label: "Regime", type: "select", options: [
      { value: "auto", label: "Pick the cheaper" }, { value: "new", label: "New (s.115BAC)" }, { value: "old", label: "Old" }] },
    { path: "salary.basic", label: "Basic salary (+DA)", type: "money" },
    { path: "salary.hra_received", label: "HRA received", type: "money" },
    { path: "rent_paid", label: "Rent paid in the year", type: "money", bank: true },
    { path: "metro", label: "Live in Delhi, Mumbai, Kolkata or Chennai", type: "bool" },
    { path: "deductions.80C", label: "80C (PPF, ELSS, LIC, EPF…)", type: "money", bank: true },
    { path: "deductions.80D_self", label: "80D health insurance (self)", type: "money", bank: true },
  ],
  US: [
    { path: "filing_status", label: "Filing status", type: "select", options: [
      { value: "single", label: "Single" }, { value: "mfj", label: "Married filing jointly" },
      { value: "mfs", label: "Married filing separately" }, { value: "hoh", label: "Head of household" }] },
    { path: "dependents", label: "Qualifying children", type: "int" },
    { path: "deductions.ira", label: "Traditional IRA contribution", type: "money", bank: true },
    { path: "deductions.hsa", label: "HSA contribution", type: "money", bank: true },
  ],
  UK: [
    { path: "deductions.pension_relief_at_source", label: "Personal pension paid (net)", type: "money", bank: true },
    { path: "deductions.gift_aid", label: "Gift Aid donations (net)", type: "money", bank: true },
  ],
};

const STATEMENT_HINT: Record<string, string> = {
  IN: "AIS / Form 26AS",
  US: "W-2 / 1099s",
  UK: "P60 / P11D / HMRC statement",
};

function getPath(profile: TaxProfile, path: string): unknown {
  return path.split(".").reduce<unknown>((node, key) => (node && typeof node === "object" ? (node as Record<string, unknown>)[key] : undefined), profile);
}

function setPath(profile: TaxProfile, path: string, value: unknown): TaxProfile {
  const keys = path.split(".");
  const next: TaxProfile = { ...profile };
  let node: Record<string, unknown> = next;
  keys.slice(0, -1).forEach((key) => {
    const child = node[key];
    node[key] = child && typeof child === "object" && !Array.isArray(child) ? { ...(child as object) } : {};
    node = node[key] as Record<string, unknown>;
  });
  const last = keys[keys.length - 1];
  if (value === undefined) delete node[last];
  else node[last] = value;
  return next;
}

function parseNumber(text: string, integer: boolean, bank: boolean): unknown {
  const trimmed = text.replace(/[,\s₹$£]/g, "");
  if (trimmed === "") return bank ? undefined : 0; // empty: let the bank data fill it
  const ok = integer ? /^\d+$/.test(trimmed) : /^\d+(\.\d{1,2})?$/.test(trimmed);
  return ok ? Number(trimmed) : text; // keep what was typed; the server says what's wrong
}

function readFile(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result ?? ""));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(file);
  });
}

export function TaxInputsPanel({ packs, dataset, inputs, busy, error, onChange, onStarter, onSample, onCompute }: {
  packs: TaxPack[];
  dataset: Dataset | null;
  inputs: Inputs;
  busy: boolean;
  error: string | null;
  onChange: (inputs: Inputs) => void;
  onStarter: (jurisdiction: string) => void;
  onSample: () => void;
  onCompute: () => void;
}) {
  const profile = inputs.profile;
  const jurisdiction = String(profile.jurisdiction ?? "").toUpperCase();
  const [text, setText] = useState(() => JSON.stringify(profile, null, 2));
  const [parseError, setParseError] = useState<string | null>(null);
  const editing = useRef(false);
  const profileFile = useRef<HTMLInputElement>(null);
  const statementFile = useRef<HTMLInputElement>(null);

  // Keep the JSON box in step with quick-field edits (but not while the user types in it).
  useEffect(() => {
    if (!editing.current) {
      setText(JSON.stringify(profile, null, 2));
      setParseError(null);
    }
  }, [profile]);

  const jurisdictions = useMemo(() => {
    const seen = new Map<string, string>();
    packs.forEach((p) => { if (!seen.has(p.jurisdiction)) seen.set(p.jurisdiction, p.country); });
    return [...seen.entries()].map(([value, country]) => ({ value, label: value, title: country }));
  }, [packs]);
  const years = packs.filter((p) => p.jurisdiction === jurisdiction);
  const fields = [...COMMON, ...(BY_JURISDICTION[jurisdiction] ?? [])];

  function update(next: TaxProfile) {
    onChange({ ...inputs, profile: next });
  }

  function onText(value: string) {
    setText(value);
    try {
      const parsed = JSON.parse(value);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("The profile must be a JSON object { … }");
      setParseError(null);
      editing.current = true;
      update(parsed as TaxProfile);
    } catch (e) {
      setParseError((e as Error).message);
    }
  }

  async function loadProfileFile(file: File | undefined) {
    if (!file) return;
    editing.current = false;
    onText(await readFile(file));
  }

  async function loadStatementFile(file: File | undefined) {
    if (!file) return;
    onChange({ ...inputs, reported_csv: await readFile(file) });
  }

  return (
    <aside className="rail" aria-label="Tax inputs">
      <Card title="Taxpayer" subtitle="The figures a return needs that a bank statement can't show. Fields left empty are read from your bank data; anything you enter wins.">
        <div className="tax-start">
          <Segmented role="group" label="Country" value={jurisdiction} onChange={(j) => onStarter(j)}
            options={jurisdictions} />
          <button type="button" className="button button-ghost" onClick={onSample} disabled={busy}
            title="Loads a synthetic Indian taxpayer: bank statement, profile and AIS">
            <Icon.Spark size={14} />Try the India example
          </button>
        </div>

        <div className="tax-fields">
          <label className="field">
            Tax year
            <select className="select" value={String(profile.tax_year ?? "")}
              onChange={(e) => update(setPath(profile, "tax_year", e.target.value))}>
              {!years.some((p) => p.tax_year === profile.tax_year) && <option value={String(profile.tax_year ?? "")}>{String(profile.tax_year ?? "choose")}</option>}
              {years.map((p) => <option key={p.id} value={p.tax_year}>{p.label}{p.status !== "final" ? ` (${p.status})` : ""}</option>)}
            </select>
          </label>
          {fields.map((field) => {
            const value = getPath(profile, field.path);
            const id = `tax-${field.path}`;
            if (field.type === "bool") {
              return (
                <label key={field.path} className="check-field" htmlFor={id}>
                  <input id={id} type="checkbox" checked={Boolean(value)}
                    onChange={(e) => { editing.current = false; update(setPath(profile, field.path, e.target.checked)); }} />
                  {field.label}
                </label>
              );
            }
            if (field.type === "select") {
              return (
                <label key={field.path} className="field" htmlFor={id}>
                  {field.label}
                  <select id={id} className="select" value={String(value ?? field.options![0].value)}
                    onChange={(e) => { editing.current = false; update(setPath(profile, field.path, e.target.value)); }}>
                    {field.options!.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </select>
                </label>
              );
            }
            return (
              <label key={field.path} className="field" htmlFor={id} title={field.hint}>
                {field.label}
                <input id={id} className="input num" inputMode={field.type === "int" ? "numeric" : "decimal"}
                  value={value == null ? "" : String(value)} placeholder={field.bank ? "from bank data" : "0"}
                  onChange={(e) => { editing.current = false; update(setPath(profile, field.path, parseNumber(e.target.value, field.type === "int", Boolean(field.bank)))); }} />
              </label>
            );
          })}
        </div>

        <details className="options">
          <summary><Icon.Chevron size={12} /> All fields (JSON): house property, business, capital gains, payments…</summary>
          <textarea className="code-input" spellCheck={false} value={text} rows={14} aria-label="Profile JSON"
            aria-invalid={parseError ? true : undefined}
            onFocus={() => { editing.current = true; }} onBlur={() => { editing.current = false; }}
            onChange={(e) => onText(e.target.value)} />
          {parseError && <p className="field-error" role="alert">{parseError}</p>}
          <div className="row-actions">
            <button type="button" className="button" onClick={() => profileFile.current?.click()}><Icon.Upload size={14} />Open profile JSON</button>
            <input ref={profileFile} type="file" accept=".json,application/json" hidden
              onChange={(e) => { void loadProfileFile(e.target.files?.[0]); e.target.value = ""; }} />
          </div>
          <p className="card-sub">Field reference: docs/14_tax_assistant.md, section 4. Examples in examples/tax/.</p>
        </details>
      </Card>

      <Card title="What the tax department already knows" subtitle={`${STATEMENT_HINT[jurisdiction] ?? "Third-party statement"}, as CSV. Optional; matched against what you declare.`}>
        <textarea className="code-input" spellCheck={false} rows={5} value={inputs.reported_csv}
          placeholder={"category,amount,tax_deducted,source\nsalary,95000,12000,Employer\ninterest_savings,1200,0,Bank"}
          aria-label="Third-party statement CSV"
          onChange={(e) => onChange({ ...inputs, reported_csv: e.target.value })} />
        <div className="row-actions">
          <button type="button" className="button" onClick={() => statementFile.current?.click()}><Icon.Upload size={14} />Open CSV</button>
          <input ref={statementFile} type="file" accept=".csv,text/csv" hidden
            onChange={(e) => { void loadStatementFile(e.target.files?.[0]); e.target.value = ""; }} />
          {inputs.reported_csv && <button type="button" className="button button-ghost" onClick={() => onChange({ ...inputs, reported_csv: "" })}>Clear</button>}
        </div>
      </Card>

      <Card>
        <label className="field">
          Work out deadlines as of
          <input className="input" type="date" value={inputs.today ?? ""}
            onChange={(e) => onChange({ ...inputs, today: e.target.value || null })} />
        </label>
        <p className="card-sub" style={{ marginTop: 8 }}>
          Leave empty for today. Late fees, interest and missed savings depend on this date.
        </p>
        <p className="card-sub" style={{ marginTop: 8 }}>
          Bank data: <b className="muted">{dataset?.source ?? "none"}</b>. Only transactions inside the tax year and in its currency are read.
        </p>
        {error && <div className="alert alert-bad" role="alert" style={{ marginTop: 12 }}><div className="alert-title"><Icon.Alert size={15} />Can't compute</div><p>{error}</p></div>}
        <button type="button" className="button button-primary tax-compute" onClick={onCompute}
          disabled={busy || Boolean(parseError) || !jurisdiction}>
          {busy ? <span className="pulse" aria-hidden="true" /> : <Icon.Shield size={15} />}
          {busy ? "Computing…" : "Compute and verify"}
        </button>
        <p className="privacy-line"><Icon.Lock size={12} />Computed on this {DEVICE}. Nothing is filed or sent.</p>
      </Card>
    </aside>
  );
}
