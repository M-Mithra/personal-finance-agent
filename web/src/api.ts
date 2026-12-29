import { ONLINE } from "./where";
import type { Goal, Plan, Answer, Dataset, Health, Overview, StatementReport, TaxInputs, TaxPack, TaxProfile, TaxResult } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly statement?: StatementReport,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    // Online there is no server: the app itself runs in a worker inside the page.
    response = ONLINE ? await (await import("./online")).send(path, init) : await fetch(path, init);
  } catch {
    throw new ApiError(ONLINE
      ? "The app could not start in this browser. Check your connection and reload, or try an up-to-date Chrome, Safari or Firefox."
      : "Can't reach the local server. Is `personal-finance-agent serve` running?", 0);
  }
  const text = await response.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    throw new ApiError(`Unexpected response from the server (${response.status}).`, response.status);
  }
  if (!response.ok) {
    const body = (data ?? {}) as { error?: string; statement?: StatementReport };
    throw new ApiError(body.error ?? `Request failed (${response.status}).`, response.status, body.statement);
  }
  return data as T;
}

export interface StatementOptions {
  currency?: string;
  date_order?: "dmy" | "mdy" | "";
  year?: string;
  account_type?: "bank" | "card" | "";
}

export const api = {
  health: () => request<Health>("/api/health"),
  dataset: () => request<Dataset>("/api/dataset"),
  useSample: () => request<Dataset>("/api/dataset/sample", { method: "POST" }),
  overview: (month: string) => request<Overview>(`/api/overview?month=${encodeURIComponent(month)}`),
  upload: (file: File, options: StatementOptions) => {
    const query = new URLSearchParams({ add: "1" });
    for (const [key, value] of Object.entries(options)) if (value) query.set(key, String(value));
    return request<Dataset>(`/api/dataset/upload?${query}`, {
      method: "POST",
      headers: { "X-Filename": encodeURIComponent(file.name) },
      body: file,
    });
  },
  plan: (month: string, goals: Goal[]) =>
    request<Plan>("/api/plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ month, goals }),
    }),
  removeFile: (key: number) =>
    request<Dataset>("/api/files/remove", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key }),
    }),
  move: (id: string, same: boolean | null) =>
    request<Dataset>("/api/moves", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, same }),
    }),
  payee: (payee: string, kind: "own" | "spending" | "forget") =>
    request<Dataset>("/api/payees", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payee, kind }),
    }),
  group: (payee: string, group: string | null) =>
    request<Dataset>("/api/categories", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payee, group }),
    }),
  ask: (question: string, provider: string | null, previous: string | null = null,
    talk: { history: { question: string; answer: string }[]; goals: Goal[] } | null = null) =>
    request<Answer>("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, provider, previous, ...talk }),
    }),
  taxPacks: () => request<TaxPack[]>("/api/tax/packs"),
  taxStarter: (jurisdiction: string) => request<TaxProfile>(`/api/tax/starter?jurisdiction=${encodeURIComponent(jurisdiction)}`),
  taxInputs: () => request<TaxInputs | null>("/api/tax/inputs"),
  taxSample: () => request<{ dataset: Dataset; inputs: TaxInputs }>("/api/tax/sample", { method: "POST" }),
  taxReport: (inputs: TaxInputs) =>
    request<TaxResult>("/api/tax/report", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(inputs),
    }),
};
