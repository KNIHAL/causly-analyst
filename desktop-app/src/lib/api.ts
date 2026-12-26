import type { ChatTurn, ToolCallEvent, ToolResultEvent } from "./types";

import { runtimeFetch } from "./runtime";

export { RUNTIME_URL } from "./runtime";

export async function checkHealth(): Promise<boolean> {
  try {
    const res = await runtimeFetch(`/health`, { signal: AbortSignal.timeout(2000) });
    return res.ok;
  } catch {
    return false;
  }
}

export type StreamEvent =
  | { type: "tool_call"; data: ToolCallEvent }
  | { type: "tool_result"; data: ToolResultEvent }
  | { type: "final"; data: { content: string } }
  | { type: "token"; data: { text: string } }
  /** The model call is being retried: discard any text streamed so far. */
  | { type: "retry"; data: Record<string, never> }
  /** One model call finished: how long it took and how many tokens it used. */
  | {
      type: "llm_usage";
      data: { seconds: number; waited_seconds: number; input_tokens: number; output_tokens: number; tool_calls: number };
    }
  | { type: "error"; data: { message: string; code?: string } };

/**
 * POSTs /chat and yields parsed SSE events as they arrive.
 *
 * provider/api_key/model are intentionally omitted here — the runtime
 * resolves the default Provider saved in Settings (see settings module +
 * desktop_runtime/main.py's _resolve_provider_choice). Pass providerOverride
 * to pick a specific connected model for one message instead (future
 * chatbox model-picker).
 *
 * The runtime sends complete `event: <n>\ndata: <json>\n\n` frames (see
 * desktop_runtime/main.py's `_sse` helper) — no partial-JSON handling needed,
 * just split on the blank-line frame separator.
 */
export async function* streamChat(
  message: string,
  history: ChatTurn[],
  system?: string,
  providerOverride?: { provider: string; api_key: string; model?: string },
  signal?: AbortSignal,
  chatId?: string,
): AsyncGenerator<StreamEvent> {
  const res = await runtimeFetch(`/chat`, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      provider: providerOverride?.provider,
      api_key: providerOverride?.api_key,
      model: providerOverride?.model,
      system,
      history: history
        .filter((t) => t.role === "user" || t.role === "assistant")
        .map((t) => ({ role: t.role, content: t.content })),
      message,
      chat_id: chatId,
    }),
  });

  if (!res.ok || !res.body) {
    const detail = await res.text().catch(() => res.statusText);
    yield { type: "error", data: { message: detail || `Request failed (${res.status})` } };
    return;
  }

  yield* readEvents(res.body);
}

/** Reattaches to the chat's answer (replayed from the start). Null when the runtime has none. */
export async function openRun(
  chatId: string,
  signal?: AbortSignal,
): Promise<AsyncGenerator<StreamEvent> | null> {
  const res = await runtimeFetch(`/chat/runs/${encodeURIComponent(chatId)}`, { signal });
  return res.ok && res.body ? readEvents(res.body) : null;
}

/** Stop: the run keeps going without its page, so it has to be told. */
export async function cancelRun(chatId: string): Promise<void> {
  await runtimeFetch(`/chat/runs/${encodeURIComponent(chatId)}/cancel`, { method: "POST" });
}

async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<StreamEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);

      const eventLine = frame.split("\n").find((l) => l.startsWith("event: "));
      const dataLine = frame.split("\n").find((l) => l.startsWith("data: "));
      if (!eventLine || !dataLine) continue;

      const type = eventLine.slice("event: ".length).trim() as StreamEvent["type"];
      const data = JSON.parse(dataLine.slice("data: ".length));
      yield { type, data } as StreamEvent;
    }
  }
}
