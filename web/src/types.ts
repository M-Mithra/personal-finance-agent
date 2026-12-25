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
  merchants: { trust: Trust; items: { name: string; total: string; count: number }[] };
  largest: {
    trust: Trust;
    items: { id: string; amount: string; merchant: string | null; description: string; category: string | null; date: string }[];
  };
  income: string;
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
}
