"use client";

import { useCallback, useEffect, useState } from "react";
import { runtimeFetch, setRuntimeToken } from "@/lib/runtime";
import { fetchRuntimeToken, isTauri } from "@/lib/tauri";

const POLL_MS = 500;
const UP_FLAG = "causly-runtime-up";

/** Pages are loaded in full when you navigate, so remember (for this window) that the runtime answered. */
function knownUp(): boolean {
  try {
    return window.sessionStorage.getItem(UP_FLAG) === "1";
  } catch {
    return false;
  }
}

function rememberUp(): void {
  try {
    window.sessionStorage.setItem(UP_FLAG, "1");
  } catch {
    // storage unavailable: the boot check simply runs again next time
  }
}
const GIVE_UP_AFTER_S = 120;

/** True once the runtime answers /health. A refused connection or a timeout is just "not yet". */
async function runtimeIsUp(): Promise<boolean> {
  const ctrl = new AbortController();
  const timer = window.setTimeout(() => ctrl.abort(), 2000);
  try {
    const res = await runtimeFetch("/health", { cache: "no-store", signal: ctrl.signal });
    return res.ok;
  } catch {
    return false;
  } finally {
    window.clearTimeout(timer);
  }
}

/**
 * Holds the app back until it can really talk to the runtime: first this launch's access token
 * (desktop app only), then a successful /health. The packaged runtime needs a while to start, and
 * until it answers every page would fail, so we show a progress screen instead of a dead UI.
 */
export default function RuntimeBoot({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<"waiting" | "ready" | "failed">("waiting");
  const [seconds, setSeconds] = useState(0);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let cancelled = false;
    const started = Date.now();
    const tick = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 1000);

    (async () => {
      try {
        if (isTauri()) setRuntimeToken(await fetchRuntimeToken());
      } catch {
        if (!cancelled) setState("failed");
        return;
      }
      if (knownUp()) {
        if (!cancelled) setState("ready");
        return;
      }
      while (!cancelled) {
        if (await runtimeIsUp()) {
          rememberUp();
          if (!cancelled) setState("ready");
          return;
        }
        if ((Date.now() - started) / 1000 > GIVE_UP_AFTER_S) {
          if (!cancelled) setState("failed");
          return;
        }
        await new Promise((r) => window.setTimeout(r, POLL_MS));
      }
    })();

    return () => {
      cancelled = true;
      window.clearInterval(tick);
    };
  }, [attempt]);

  const retry = useCallback(() => {
    setSeconds(0);
    setState("waiting");
    setAttempt((n) => n + 1);
  }, []);

  if (state === "ready") return <>{children}</>;

  return (
    <div className="grid h-full w-full place-items-center bg-background">
      <div className="text-center">
        <span
          className={`mx-auto grid h-12 w-12 place-items-center rounded-xl bg-text-primary font-display text-2xl leading-none text-background ${
            state === "waiting" ? "pulse-ring" : ""
          }`}
        >
          C
        </span>
        {state === "waiting" && (
          <div role="status" aria-live="polite" className="mt-5 max-w-xs text-sm text-text-secondary">
            <p>Starting the analysis engine…</p>
            {seconds >= 6 && (
              <p className="mt-1 text-xs text-text-muted">
                This can take up to a minute when the app opens ({seconds}s).
              </p>
            )}
          </div>
        )}
        {state === "failed" && (
          <div role="alert" className="mt-5 max-w-xs text-sm text-text-secondary">
            <p>The analysis engine didn&apos;t start. Close the app and open it again.</p>
            <button
              type="button"
              onClick={retry}
              className="mt-3 cursor-pointer rounded-md border border-border px-3 py-1.5 text-text-primary hover:bg-surface"
            >
              Try again
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
