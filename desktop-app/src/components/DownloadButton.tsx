"use client";

import { useState } from "react";
import { Check, Download, Loader2 } from "lucide-react";
import { saveToDownloads } from "@/lib/artifactsApi";

/** Downloads once per click and says where the file went. */
export default function DownloadButton({ id, className }: { id: number; className: string }) {
  const [state, setState] = useState<"idle" | "saving" | "saved" | "failed">("idle");
  const [path, setPath] = useState("");

  async function save() {
    setState("saving");
    try {
      setPath(await saveToDownloads(id));
      setState("saved");
    } catch {
      setState("failed");
    }
  }

  return (
    <button type="button" onClick={save} disabled={state === "saving"} title={path} className={className}>
      <span role="status">
        {state === "saving"
          ? "Saving\u2026"
          : state === "saved"
            ? "Saved to Downloads"
            : state === "failed"
              ? "Failed, try again"
              : "Download"}
      </span>
      {state === "saving" ? (
        <Loader2 size={12} className="animate-spin" />
      ) : state === "saved" ? (
        <Check size={12} />
      ) : (
        <Download size={12} />
      )}
    </button>
  );
}
