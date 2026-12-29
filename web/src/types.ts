// Shapes of the JSON returned by src/personal_finance_agent/web/server.py.

export type Trust = "verified" | "failed" | "inconclusive" | "unverified" | string;

export interface Provider {
  id: "ollama" | "gemini" | null;
  label: string;
  available: boolean;
  note: string;
}

export interface Health {
  version: string;
  providers: Provider[];
}

export interface Check {
  name: string;
  passed: boolean;
  detail: string;
  page: number | null;
  line: number | null;
}

export interface StatementReport {
  source: string;
  status: "reconciled" | "partial" | "failed" | "unverified";
  reconciled: boolean;
  account_type: "bank" | "card";
  currency: string;
  date_order: string | null;
  transactions: number;
  opening_balance: string | null;
  closing_balance: string | null;
  computed_closing_balance: string | null;
  total_out: string;
  total_in: string;
  checks: Check[];
  issues: string[];
  notes: string[];
}

/** Large payments to one payee; only the user knows whether they are spending. */
export interface PayeeQuestion {
  transaction_id: string;
  date: string;
  payee: string;
  amount: string;
  currency: string;
  payments: string;
  percent_of_spending: string;
}

export interface Dataset {
  source: string;
  kind: "sample" | "csv" | "statement";
  transactions: number;
  rejected_rows: number;
  rejected: { row: number; issues: string[] }[];
  date_range: [string, string] | null;
  months: string[];
  currency: string | null;
  currencies: string[];
  directions: Record<string, number>;
  monthly_spending: { month: string; total: string; currency: string }[];
  statement: StatementReport | null;
  own_transfers: number;
  own_payees: string[];
  questions_for_user: PayeeQuestion[];
  notices?: Notice[];
  outlook?: Outlook | null;
  story?: Story | null;
  /** Groups to choose from when the tool sorts this file; empty when it has its own categories. */
  groups?: string[];
  sorted_by_user?: string[];
  /** The user's files, oldest first; empty for a sample. */
  files: LoadedFile[];
  file_notes: string[];
  moves: Move[];
}

export interface LoadedFile {
  key: number;
  name: string;
  transactions: number;
  date_range: [string, string] | null;
  statement: StatementReport | null;
}

/** Money that left one file's account and may have reached another's. `same` is the user's answer. */
export interface Move {
  id: string;
  amount: string;
  currency: string;
  out_date: string;
  in_date: string;
  to: string;
  from: string;
  out_file: string;
  in_file: string;
  same: boolean | null;
}

export interface Expected { payee: string; amount: string; date: string; confirmed: boolean; late: boolean }

/** What to expect after the data ends. The month-end total is an estimate. */
export interface Outlook {
  currency: string;
  data_end: string;
  bills: Expected[];
  bills_total: string;
  income: Expected[];
  estimate: { month: string; total: string; spent: string; regular: string; everyday: string; days_left: number } | null;
}

/** A monthly limit ("all", "group", "payee"), or money to have left over ("save"). */
export interface Goal { kind: "all" | "group" | "payee" | "save"; name: string; amount: string; currency: string }
export interface GoalProgress extends Goal {
  status: "met" | "missed" | "over" | "close" | "running" | "no_income" | "other_currency";
  so_far: string | null;
  left: string | null;
  daily: string | null;
  percent: number;
}
export interface Lever { kind: "group" | "payee"; name: string; monthly: string }
export interface Plan {
  month: string;
  currency: string;
  partial: boolean;
  days_left: number;
  goals: GoalProgress[];
  levers: Lever[];
  basis: string;
  groups: string[];
  spent: string;
  left_over: string | null;
}

/** The latest month in a few sentences, with one thing worth doing. */
export interface Story { month: string; lines: string[]; todo: { text: string; goal: Pick<Goal, "kind" | "name"> | null } | null }

export interface Notice { kind: string; title: string; detail: string; question: string | null }

export interface Day {
  day: number;
  total: string;
  count: number;
  /** `moved` payments went to the user's own account and are not in `total`. */
  payments?: { id: string; amount: string; merchant: string | null; description: string; category: string | null; moved: boolean }[];
}

export interface Overview {
  month: string;
  currency: string;
  mixed_currencies: boolean;
  summary: { total: string; count: number; trust: Trust };
  comparison: {
    previous_month: string;
    previous_total: string;
    absolute_difference: string;
    percentage_difference: string | null;
    direction: "increase" | "decrease" | "no_change" | "not_computed";
    trust: Trust;
  } | null;
  categories: {
    trust: Trust;
    items: { name: string; total: string; count: number; share: string | null }[];
    uncategorized: string;
  };
  merchants: { trust: Trust; items: { name: string; total: string; count: number; category?: string | null }[] };
  unsorted?: { name: string; total: string; count: number }[];
  largest: {
    trust: Trust;
    items: { id: string; amount: string; merchant: string | null; description: string; category: string | null; date: string }[];
  };
  income: string;
  received?: { count: number; payers: Overview["merchants"]["items"]; largest: Overview["largest"]["items"] };
  days?: Day[];
  transfers?: { count: number; total: string };
}

export type ResponseStatus =
  | "verified" | "ambiguous" | "unsupported" | "failed_verification" | "incomplete" | "error" | "pending" | string;

export interface Evidence {
  action_name: string;
  success: boolean;
  result_summary?: Record<string, unknown> | null;
  error?: string;
}

export interface Answer {
  request: string;
  /** The full question a follow-up was taken as, if it was one. */
  understood_as?: string | null;
  response: string;
  response_status: ResponseStatus;
  intent: string;
  intent_status: string;
  periods: string[];
  tools: string[];
  verification: { tool: string; trust: Trust; status: string }[];
  errors: string[];
  notes: string[];
  model: string | null;
  llm_steps: number;
  termination_reason: string | null;
  execution_id: string;
  duration_ms: number | null;
  error_categories: string[];
  trajectory: { stage: string; description: string }[];
  evidence: Evidence[];
  /** What the AI coach looked up, in words, and a goal it offers. */
  steps?: string[];
  proposal?: Goal | null;
}

// ---- tax (src/personal_finance_agent/web/tax_api.py; shapes from tax/report.py) ----

export interface TaxSource { title: string; url: string }

export interface TaxPack {
  id: string;
  engine: string;
  jurisdiction: string;
  country: string;
  tax_year: string;
  label: string;
  currency: string;
  period: [string, string];
  law: string;
  verified_on: string;
  status: string;
  sources: TaxSource[];
  notes: string[];
  regimes: string[];
  filing_statuses: string[];
}

export type TaxProfile = Record<string, unknown>;

export interface TaxInputs {
  profile: TaxProfile;
  reported_csv: string;
  today: string | null;
}

export interface TaxLine {
  key: string;
  label: string;
  amount: string;
  kind: "income" | "exempt" | "deduction" | "subtotal" | "tax" | "relief" | "levy" | "credit" | "payment" | "total" | "memo" | string;
  section?: string;
  note?: string;
  evidence?: { source: string; transaction_ids?: string[]; note?: string };
}

export interface TaxComputation {
  pack_id: string;
  currency: string;
  regime: string;
  regime_label: string;
  lines: TaxLine[];
  gross_income: string;
  total_deductions: string;
  taxable_income: string;
  total_tax: string;
  taxes_paid: string;
  balance_due: string;
  marginal_rate: string;
  effective_rate: string;
  slab_breakdown: { lower: string; upper: string | null; rate: string; taxable: string; tax: string }[];
  warnings: string[];
  assumptions: string[];
}

export interface TaxDeadline {
  key: string;
  label: string;
  date: string;
  kind: string;
  days_left: number;
  status: "passed" | "due_soon" | "upcoming" | string;
  note: string;
}

export interface TaxFlag {
  severity: "critical" | "high" | "medium" | "info" | string;
  title: string;
  detail: string;
  action: string;
  rule: string;
  amount: string | null;
  transaction_ids: string[];
}

export interface TaxSuggestion {
  key: string;
  title: string;
  action: string;
  amount: string;
  saving: string;
  return_pct: string | null;
  position: string;
  conditions: string;
  deadline: string | null;
}

export interface TaxReconRow {
  item: string;
  reported: string;
  declared: string;
  difference: string;
  status: string;
  action: string;
  sources: string[];
}

export interface TaxReport {
  pack: TaxPack;
  today: string;
  headline: string;
  computation: TaxComputation;
  verification: { trust: Trust; checks: { name: string; ok: boolean; detail: string }[] };
  comparison: {
    recommended: string;
    saving: string;
    breakeven_extra_deductions: string | null;
    positions: Record<string, { regime_label: string; total_tax: string; taxable_income: string; balance_due: string; trust: Trust }>;
    notes: string[];
  };
  bank: {
    applied: { field: string; amount: string; transaction_ids: string[]; note: string }[];
    candidates: { kind: string; title: string; amount: string; transaction_ids: string[]; action: string }[];
    notes: string[];
    transactions_in_period: number;
    transactions_out_of_period: number;
    transactions_other_currency: number;
  } | null;
  reported: { statement: string; rows: TaxReconRow[]; credits_applied: string; issues: number; notes: string[] } | null;
  forms: {
    form: string; title: string; reasons: string[]; ruled_out: Record<string, string>; schedules: string[];
    must_file: boolean; must_file_reasons: string[]; caveats: string[];
  };
  advance_tax: {
    applicable: boolean; basis: string; total_interest: string; interest_234b: string; interest_234c: string;
    installments: { label: string; due: string; cumulative_pct: string; required: string; paid_by_due: string; shortfall: string; interest: string; status: string }[];
    next_due: { label: string; due: string; required: string } | null;
    notes: string[];
  };
  flags: TaxFlag[];
  deadlines: TaxDeadline[];
  plan: { baseline_tax: string; suggestions: TaxSuggestion[]; ideas: string[]; missed: TaxSuggestion[]; total_saving_if_all: string };
  documents: string[];
  notes: string[];
  disclaimer: string;
}

export interface TaxResult {
  report: TaxReport;
  markdown: string;
  inputs: TaxInputs;
}
