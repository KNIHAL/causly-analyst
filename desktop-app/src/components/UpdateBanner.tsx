"use client";

import { useEffect, useState } from "react";
import { checkForUpdate, isTauri, type AvailableUpdate } from "@/lib/tauri";

const FIRST_CHECK_DELAY_MS = 5000;

/**
 * Checks for a new version a few seconds after the app opens and, if there is one, offers a
 * one-click "Update and restart". Silent when offline or already up to date. Desktop app only.
 */
export default function UpdateBanner() {
  const [update, setUpdate] = useState<AvailableUpdate | null>(null);
  const [phase, setPhase] = useState<"offer" | "installing" | "failed" | "dismissed">("offer");
  const [percent, setPercent] = useState<number | null>(null);

  useEffect(() => {
    if (!isTauri()) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      checkForUpdate()
        .then((found) => {
          if (!cancelled) setUpdate(found);
        })
        .catch(() => {
          /* offline, or no release yet: stay quiet */
        });
    }, FIRST_CHECK_DELAY_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, []);

  if (!update || phase === "dismissed") return null;

  const install = async () => {
    setPhase("installing");
    try {
      await update.install(setPercent);
    } catch {
      setPhase("failed");
    }
  };

  return (
    <div
      role="status"
      className="fixed bottom-4 right-4 z-50 w-72 rounded-lg border border-border bg-surface p-4 text-sm shadow-lg"
    >
      {phase === "offer" && (
        <>
          <p className="font-medium text-text-primary">Version {update.version} is available</p>
          <p className="mt-1 text-text-secondary">Update now, the app restarts when it is done.</p>
          <div className="mt-3 flex gap-2">
            <button
              type="button"
              onClick={install}
              className="cursor-pointer rounded-md bg-text-primary px-3 py-1.5 text-background"
            >
              Update and restart
            </button>
            <button
              type="button"
              onClick={() => setPhase("dismissed")}
              className="cursor-pointer rounded-md px-3 py-1.5 text-text-secondary hover:bg-background"
            >
              Later
            </button>
          </div>
        </>
      )}
      {phase === "installing" && (
        <p className="text-text-primary">
          {percent === null || percent >= 100 ? "Installing, the app will restart…" : `Downloading… ${percent}%`}
        </p>
      )}
      {phase === "failed" && (
        <>
          <p className="text-text-primary">The update did not install.</p>
          <p className="mt-1 text-text-secondary">Your data is untouched. Try again, or download the installer from the releases page.</p>
          <button
            type="button"
            onClick={install}
            className="mt-3 cursor-pointer rounded-md border border-border px-3 py-1.5 text-text-primary hover:bg-background"
          >
            Try again
          </button>
        </>
      )}
    </div>
  );
}
