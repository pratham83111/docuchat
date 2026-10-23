import type { Doc } from "./api";

export function isReady(doc: Doc): boolean {
  return doc.status === "ready";
}

// Queued and processing documents will change on their own; ready and failed ones will not.
export function needsPolling(docs: Doc[]): boolean {
  return docs.some((d) => d.status === "queued" || d.status === "processing");
}
