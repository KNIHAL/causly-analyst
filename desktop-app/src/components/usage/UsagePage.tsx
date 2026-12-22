"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertCircle, RefreshCw } from "lucide-react";
import { describeError } from "@/lib/dataApi";
import {
  formatSeconds,
  formatTokens,
  getUsage,
  type UsagePeriod,
  type UsageSummary,
} from "@/lib/usageApi";

const PERIODS: { id: UsagePeriod; label: string }[] = [
  { id: "today", label: "Today" },
  { id: "month", label: "This month" },
  { id: "all", label: "All time" },
];

type LoadState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; data: UsageSummary };

function Label({ children }: { children: string }) {
  return (
    <div className="font-mono text-[10px] uppercase tracking-widest text-text-muted">{children}</div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-xl border border-border bg-surface p-4">
      <Label>{label}</Label>
      <div className="mt-2 font-display text-3xl text-text-primary tabular-nums">{value}</div>
      {hint && <div className="mt-1 font-mono text-[11px] text-text-muted">{hint}</div>}
    </div>
  );
}

function shortDate(iso: string): string {
  const [, m, d] = iso.split("-");
  return `${Number(d)}/${Number(m)}`;
}

export default function UsagePage() {
  const [period, setPeriod] = useState<UsagePeriod>("month");
  const [state, setState] = useState<LoadState>({ status: "loading" });

  const [reloadKey, setReloadKey] = useState(0);

  // Fetches whenever the period changes or Refresh/Retry is pressed. The handlers below put the
  // page into its loading state; the effect only reports the result (once, unless superseded).
  useEffect(() => {
    let current = true;
    getUsage(period)
      .then((data) => current && setState({ status: "ready", data }))
      .catch((e) => current && setState({ status: "error", message: describeError(e) }));
    return () => {
      current = false;
    };
  }, [period, reloadKey]);

  const reload = useCallback(() => {
    setState({ status: "loading" });
    setReloadKey((k) => k + 1);
  }, []);

  const choose = useCallback((p: UsagePeriod) => {
    setState({ status: "loading" });
    setPeriod(p);
  }, []);

  const data = state.status === "ready" ? state.data : null;
  const maxDay = useMemo(
    () => Math.max(1, ...(data?.by_day ?? []).map((d) => d.input_tokens + d.output_tokens)),
    [data],
  );
  const empty = data !== null && data.totals.calls === 0;

  return (
    <div className="h-full overflow-y-auto bg-background">
      <div className="mx-auto w-full max-w-3xl px-6 py-10">
        <div className="animate-rise flex items-end justify-between gap-4">
          <div>
            <h1 className="font-display text-4xl text-text-primary">Usage</h1>
            <p className="mt-2 text-sm text-text-secondary">
              Tokens and time the analyst has used on your model providers.
            </p>
          </div>
          <button
            onClick={reload}
            aria-label="Refresh"
            title="Refresh"
            className="grid h-8 w-8 place-items-center rounded-md border border-border bg-surface text-text-secondary transition-colors hover:border-accent hover:text-text-primary"
          >
            <RefreshCw size={14} className={state.status === "loading" ? "animate-spin" : ""} />
          </button>
        </div>

        <div className="mt-6 inline-flex rounded-lg border border-border bg-surface p-0.5">
          {PERIODS.map((p) => (
            <button
              key={p.id}
              onClick={() => choose(p.id)}
              aria-pressed={period === p.id}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                period === p.id
                  ? "bg-surface-elevated text-text-primary"
                  : "text-text-secondary hover:text-text-primary"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>

        {state.status === "error" && (
          <div className="animate-rise mt-6 flex items-start gap-3 rounded-xl border border-danger/40 bg-danger/10 px-4 py-3 text-sm text-danger">
            <AlertCircle size={16} className="mt-0.5 shrink-0" />
            <div className="min-w-0 flex-1">
              <div className="font-medium">Couldn&rsquo;t load usage</div>
              <div className="mt-0.5 text-danger/90">{state.message}</div>
            </div>
            <button
              onClick={reload}
              className="rounded-md border border-danger/40 px-2.5 py-1 text-xs font-medium hover:bg-danger/10"
            >
              Retry
            </button>
          </div>
        )}

        {state.status === "loading" && (
          <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[0, 1, 2, 3].map((i) => (
              <div key={i} className="h-24 animate-pulse rounded-xl bg-surface-hover" />
            ))}
          </div>
        )}

        {data && empty && (
          <div className="animate-rise mt-6 rounded-xl border border-border bg-surface px-6 py-12 text-center">
            <div className="text-sm font-medium text-text-primary">No usage in this period</div>
            <p className="mx-auto mt-1 max-w-sm text-xs text-text-secondary">
              Ask the analyst a question and its tokens and time will show up here. Questions asked
              before this page existed are not counted.
            </p>
          </div>
        )}

        {data && !empty && (
          <>
            <div className="animate-rise mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Stat label="Questions" value={String(data.totals.questions)} />
              <Stat label="Model calls" value={String(data.totals.calls)} />
              <Stat
                label="Tokens"
                value={formatTokens(data.totals.total_tokens)}
                hint={`${formatTokens(data.totals.input_tokens)} in · ${formatTokens(data.totals.output_tokens)} out`}
              />
              <Stat label="Model time" value={formatSeconds(data.totals.seconds)} />
            </div>

            <section className="animate-rise mt-8">
              <Label>Tokens per day</Label>
              <div className="mt-2 rounded-xl border border-border bg-surface p-4">
                <div className="flex h-32 items-end gap-1" role="img" aria-label="Tokens per day">
                  {data.by_day.map((d) => {
                    const total = d.input_tokens + d.output_tokens;
                    return (
                      <div
                        key={d.date}
                        title={`${d.date}: ${formatTokens(total)} tokens, ${d.questions} question${d.questions === 1 ? "" : "s"}`}
                        className="flex h-full min-w-[3px] flex-1 items-end"
                      >
                        <div
                          className={`w-full rounded-t ${total > 0 ? "bg-accent" : "bg-border-subtle"}`}
                          style={{ height: `${total > 0 ? Math.max(4, (total / maxDay) * 100) : 2}%` }}
                        />
                      </div>
                    );
                  })}
                </div>
                <div className="mt-2 flex justify-between font-mono text-[10px] text-text-muted">
                  <span>{shortDate(data.by_day[0].date)}</span>
                  <span>{shortDate(data.by_day[data.by_day.length - 1].date)}</span>
                </div>
              </div>
            </section>

            <section className="animate-rise mt-8">
              <Label>By model</Label>
              <div className="mt-2 overflow-hidden rounded-xl border border-border bg-surface">
                {data.by_model.map((m) => (
                  <div
                    key={`${m.provider}/${m.model}`}
                    className="flex items-center gap-3 border-b border-border-subtle px-4 py-2.5 last:border-b-0"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="truncate font-mono text-xs text-text-primary">{m.model}</div>
                      <div className="font-mono text-[10px] uppercase text-text-muted">{m.provider}</div>
                    </div>
                    <div className="hidden w-20 text-right font-mono text-[11px] text-text-muted sm:block">
                      {m.questions} q
                    </div>
                    <div className="hidden w-16 text-right font-mono text-[11px] text-text-muted sm:block">
                      {formatSeconds(m.seconds)}
                    </div>
                    <div className="w-20 text-right font-mono text-xs text-text-primary tabular-nums">
                      {formatTokens(m.total_tokens)}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </>
        )}

        <p className="mt-8 text-xs leading-relaxed text-text-muted">
          This counts only what this app sent to your model providers, on this computer. Your
          provider&rsquo;s own dashboard is the source of truth for billing and rate limits. Only
          numbers are saved here, never your questions or data.
        </p>
      </div>
    </div>
  );
}
