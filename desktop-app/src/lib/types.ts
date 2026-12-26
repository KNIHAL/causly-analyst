export type Role = "user" | "assistant" | "tool";

export interface ToolCallEvent {
  name: string;
  arguments: Record<string, unknown>;
}

export interface ToolResultEvent {
  name: string;
  content: string;
}

import type { TurnUsage } from "./usageApi";

export interface ChatTurn {
  id: string;
  role: Role;
  content: string;
  /** True when content is an error message from the runtime. */
  error?: boolean;
  /** True when the user pressed Stop before the answer arrived. */
  stopped?: boolean;
  /** The answer is still being worked on by the runtime. */
  pending?: boolean;
  /** Text of the current model reply is still arriving (shown as a live draft). */
  streaming?: boolean;
  /** Some of this answer arrived live, so it should not be re-typed when it completes. */
  streamed?: boolean;
  /** Tokens and time this answer used (all its model calls). */
  usage?: TurnUsage;
  toolActivity?: (
    | { kind: "call"; data: ToolCallEvent }
    | { kind: "result"; data: ToolResultEvent }
  )[];
}
