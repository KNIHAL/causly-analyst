"use client";

import { useState } from "react";
import { Download, FileText } from "lucide-react";
import { downloadUrl, pdfPreviewUrl } from "@/lib/artifactsApi";

const action =
  "flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-text-secondary hover:bg-surface-hover hover:text-text-primary";

/** A file the answer created: download it from the chat, and preview it if it is a PDF. */
export default function FileCard({ id, name }: { id: number; name: string }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="overflow-hidden rounded-lg border border-border bg-surface">
      <div className="flex items-center gap-2 px-3 py-2">
        <FileText size={14} className="shrink-0 text-text-muted" />
        <span className="min-w-0 flex-1 truncate text-xs text-text-primary">{name}</span>
        {name.toLowerCase().endsWith(".pdf") && (
          <button type="button" onClick={() => setOpen((v) => !v)} className={action}>
            {open ? "Hide preview" : "Preview"}
          </button>
        )}
        <a href={downloadUrl(id)} className={action}>
          Download <Download size={11} />
        </a>
      </div>
      {open && <iframe src={pdfPreviewUrl(id)} title={name} className="h-[480px] w-full bg-white" />}
    </div>
  );
}
