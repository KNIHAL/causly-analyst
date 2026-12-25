/**
 * Bridge to the Tauri shell. Everything here is a no-op or unreachable in a plain browser
 * (`npm run dev`), where isTauri() is false; the Tauri packages are imported lazily so the
 * web build never loads them.
 */

export function isTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

/** The access token the shell gave the runtime when it started it (see src-tauri/src/lib.rs). */
export async function fetchRuntimeToken(): Promise<string> {
  const { invoke } = await import("@tauri-apps/api/core");
  return invoke<string>("runtime_token");
}

/** Native "choose a folder" dialog. Resolves to null when the user cancels. */
export async function pickFolder(): Promise<string | null> {
  const { open } = await import("@tauri-apps/plugin-dialog");
  const picked = await open({
    directory: true,
    multiple: false,
    title: "Choose your data folder",
  });
  return typeof picked === "string" ? picked : null;
}

export interface AvailableUpdate {
  version: string;
  notes: string | null;
  /** Downloads, stops the runtime, installs and restarts. `onProgress` gets 0-100, or null when unknown. */
  install: (onProgress: (percent: number | null) => void) => Promise<void>;
}

/** Asks GitHub Releases whether a newer signed version exists. Null when up to date. */
export async function checkForUpdate(): Promise<AvailableUpdate | null> {
  const { check } = await import("@tauri-apps/plugin-updater");
  const update = await check();
  if (!update) return null;
  return {
    version: update.version,
    notes: update.body ?? null,
    install: async (onProgress) => {
      let total = 0;
      let done = 0;
      await update.download((event) => {
        if (event.event === "Started") total = event.data.contentLength ?? 0;
        else if (event.event === "Progress") {
          done += event.data.chunkLength;
          onProgress(total ? Math.min(100, Math.round((done / total) * 100)) : null);
        }
      });
      // The installer replaces the runtime executable, so stop the runtime first.
      const { invoke } = await import("@tauri-apps/api/core");
      await invoke("stop_runtime");
      await update.install();
      const { relaunch } = await import("@tauri-apps/plugin-process");
      await relaunch();
    },
  };
}
