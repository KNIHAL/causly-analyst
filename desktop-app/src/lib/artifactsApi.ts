import { runtimeFetch, runtimeUrl } from "./runtime";
import { chartUrlFromPath } from "./toolSteps";

/** Summary row from GET /artifacts (a finalized chart, export or report). */
export interface Artifact {
  id: number;
  artifact_type: string;
  title: string;
  file_path: string;
  created_at: string;
}

export async function listArtifacts(): Promise<Artifact[]> {
  const res = await runtimeFetch(`/artifacts`);
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(text || `Request failed (${res.status})`);
  }
  const data = (await res.json()) as { artifacts: Artifact[] };
  return data.artifacts;
}

export async function deleteArtifact(id: number): Promise<void> {
  const res = await runtimeFetch(`/artifacts/${id}`, { method: "DELETE" });
  if (res.status === 405) {
    throw new Error("The analysis engine is out of date and cannot delete yet. Restart the app.");
  }
  if (!res.ok && res.status !== 404) {
    const text = await res.text().catch(() => "");
    throw new Error(text || `Request failed (${res.status})`);
  }
}

/** Saves a copy into the Downloads folder and returns where it went. */
export async function saveToDownloads(id: number): Promise<string> {
  const res = await runtimeFetch(`/artifacts/${id}/save`, { method: "POST" });
  if (!res.ok) throw new Error("Could not save the file.");
  return ((await res.json()) as { path: string }).path;
}

/** A PDF shown in a frame (the plain download URL would save it instead). */
export function pdfPreviewUrl(id: number): string {
  return runtimeUrl(`/artifacts/${id}/download?inline=true`);
}

/** Charts and PDFs are viewable in a frame; other types are download-only. */
export function viewUrl(a: Artifact): string | null {
  if (a.artifact_type === "chart") return chartUrlFromPath(a.file_path);
  return a.file_path.toLowerCase().endsWith(".pdf") ? pdfPreviewUrl(a.id) : null;
}

/** The runtime stores naive UTC timestamps (no "Z"), so mark them as UTC. */
export function formatCreated(iso: string): string {
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso);
  const d = new Date(hasZone ? iso : `${iso}Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
