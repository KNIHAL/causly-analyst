import { runtimeFetch } from "./runtime";

export type UsagePeriod = "today" | "month" | "all";

export interface UsageTotals {
  /** Questions asked (one question can take several model calls). */
  questions: number;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  seconds: number;
}

export interface UsageByModel extends UsageTotals {
  provider: string;
  model: string;
}

export interface UsageByDay {
  date: string;
  questions: number;
  calls: number;
  input_tokens: number;
  output_tokens: number;
}

export interface UsageSummary {
  period: UsagePeriod;
  since: string | null;
  totals: UsageTotals;
  by_model: UsageByModel[];
  by_day: UsageByDay[];
}

/** What one answer used, summed from the `llm_usage` events of its run. */
export interface TurnUsage {
  calls: number;
  input_tokens: number;
  output_tokens: number;
  seconds: number;
}

export async function getUsage(period: UsagePeriod): Promise<UsageSummary> {
  const res = await runtimeFetch(`/usage?period=${period}`);
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(text || `Request failed (${res.status})`);
  }
  return res.json() as Promise<UsageSummary>;
}

/** 950 -> "950", 12,340 -> "12.3k", 2,500,000 -> "2.50M". */
export function formatTokens(n: number): string {
  if (n < 1000) return String(n);
  if (n < 1_000_000) return `${(n / 1000).toFixed(n < 10_000 ? 2 : 1).replace(/\.?0+$/, "")}k`;
  return `${(n / 1_000_000).toFixed(2)}M`;
}

export function formatSeconds(s: number): string {
  if (s < 60) return `${s < 10 ? s.toFixed(1) : Math.round(s)}s`;
  const m = Math.floor(s / 60);
  return `${m}m ${Math.round(s - m * 60)}s`;
}

/** Adds one `llm_usage` event to a turn's running total. */
export function addUsage(
  prev: TurnUsage | undefined,
  event: { seconds: number; input_tokens: number; output_tokens: number },
): TurnUsage {
  const u = prev ?? { calls: 0, input_tokens: 0, output_tokens: 0, seconds: 0 };
  return {
    calls: u.calls + 1,
    input_tokens: u.input_tokens + event.input_tokens,
    output_tokens: u.output_tokens + event.output_tokens,
    seconds: u.seconds + event.seconds,
  };
}
