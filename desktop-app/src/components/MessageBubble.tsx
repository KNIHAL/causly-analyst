"use client";

import { AlertCircle, Square } from "lucide-react";
import type { ChatTurn } from "@/lib/types";
import { chartUrlFromResult, fileFromResult, pairToolSteps } from "@/lib/toolSteps";
import ChartCard from "./chat/ChartCard";
import FileCard from "./chat/FileCard";
import ToolStep from "./chat/ToolStep";
import Markdown from "./chat/Markdown";
import TypedText from "./chat/TypedText";

function Marker({ children, accent }: { children: string; accent?: boolean }) {
  return (
    <div className="flex items-center gap-2 font-mono text-[10px] uppercase tracking-widest text-text-muted">
      <span className={`h-px w-4 ${accent ? "bg-accent" : "bg-border"}`} />
      {children}
    </div>
  );
}

export default function MessageBubble({
  turn,
  pending = false,
}: {
  turn: ChatTurn;
  pending?: boolean;
}) {
  if (turn.role === "user") {
    return (
      <section className="animate-rise space-y-2 pt-8 pb-4">
        <Marker accent>Question</Marker>
        <p className="whitespace-pre-wrap font-display text-2xl leading-snug text-text-primary">
          {turn.content}
        </p>
      </section>
    );
  }

  const steps = pairToolSteps(turn.toolActivity ?? []);
  const charts = steps
    .map((s) => (s.result ? chartUrlFromResult(s.result.content) : null))
    .filter((u): u is string => !!u);
  const files = steps
    .map((s) => (s.result ? fileFromResult(s.result.content) : null))
    .filter((f) => !!f && !f.name.endsWith(".html")) as { id: number; name: string }[];

  return (
    <section className="space-y-3 pb-6">
      <Marker>Analysis</Marker>

      {steps.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-border bg-surface">
          {steps.map((s, i) => (
            <ToolStep key={i} step={s} index={i} running={pending && !s.result} />
          ))}
        </div>
      )}

      {charts.map((url) => (
        <div key={url} className="animate-rise">
          <ChartCard url={url} />
        </div>
      ))}

      {files.map((f) => (
        <FileCard key={f.id} id={f.id} name={f.name} />
      ))}

      {turn.stopped ? (
        <div className="space-y-2">
          {turn.content && (
            <Markdown text={turn.content} />
          )}
        <div className="animate-rise flex items-center gap-2 font-mono text-xs text-text-muted">
          <Square size={10} fill="currentColor" />
          Stopped
        </div>
              </div>
      ) : turn.error ? (
        <div className="animate-rise flex items-start gap-2 rounded-xl border border-danger/40 bg-danger/10 px-3 py-2.5 text-sm text-danger">
          <AlertCircle size={15} className="mt-0.5 shrink-0" />
          <span className="whitespace-pre-wrap">{turn.content}</span>
        </div>
      ) : turn.streaming ? (
        <div>
          <Markdown text={turn.content} />
          <span className="caret" />
        </div>
      ) : turn.content ? (
        <TypedText text={turn.content} animate={pending && !turn.streamed} />
      ) : pending ? (
        <div className="flex items-center gap-2.5 font-mono text-xs text-text-muted">
          <span className="pulse-ring h-2 w-2 rounded-full bg-accent" />
          Analysing…
        </div>
      ) : null}

    </section>
  );
}
