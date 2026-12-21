"use client";

import { useEffect } from "react";
import { createPortal } from "react-dom";
import { Trash2 } from "lucide-react";

/** A small centered "are you sure?" dialog for destructive actions. Cancel has the focus. */
export default function ConfirmDialog({
  title,
  detail,
  description,
  confirmLabel = "Delete",
  busy = false,
  onConfirm,
  onCancel,
}: {
  title: string;
  /** What is about to be removed (shown in a small box under the title). */
  detail?: string;
  description: string;
  confirmLabel?: string;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel, busy]);

  // Portal on <body> so animated ancestors (transform) can't shrink the overlay.
  return createPortal(
    <div
      className="fixed inset-0 z-[60] grid place-items-center bg-black/50 p-6 backdrop-blur-sm"
      onClick={busy ? undefined : onCancel}
    >
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        aria-describedby="confirm-desc"
        onClick={(e) => e.stopPropagation()}
        className="animate-rise w-full max-w-sm rounded-2xl border border-border bg-surface p-5 shadow-2xl"
      >
        <div className="flex items-start gap-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-danger/10 text-danger">
            <Trash2 size={16} />
          </span>
          <div className="min-w-0 flex-1">
            <h2 id="confirm-title" className="text-sm font-medium text-text-primary">
              {title}
            </h2>
            {detail && (
              <div className="mt-2 truncate rounded-md bg-surface-hover px-2 py-1 text-xs text-text-primary">
                {detail}
              </div>
            )}
            <p id="confirm-desc" className="mt-2 text-xs leading-relaxed text-text-secondary">
              {description}
            </p>
          </div>
        </div>
        <div className="mt-5 flex justify-end gap-2">
          <button
            autoFocus
            disabled={busy}
            onClick={onCancel}
            className="rounded-lg border border-border px-3.5 py-1.5 text-xs font-medium text-text-secondary transition-colors hover:border-accent hover:text-text-primary disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            disabled={busy}
            onClick={onConfirm}
            className="rounded-lg bg-danger px-3.5 py-1.5 text-xs font-medium text-white transition-all hover:brightness-110 active:scale-95 disabled:opacity-60"
          >
            {busy ? "Working\u2026" : confirmLabel}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
