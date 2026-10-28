import type { Doc } from "./api";

export function isReady(doc: Doc): boolean {
  return doc.status === "ready";
}

// Samples are shared, and queued or processing documents are still being worked on.
export function isRemovable(doc: Doc): boolean {
  return !doc.is_sample && (doc.status === "ready" || doc.status === "failed");
}

export function withoutDoc(docs: Doc[], id: string): Doc[] {
  return docs.filter((d) => d.id !== id);
}

// Queued and processing documents will change on their own; ready and failed ones will not.
export function needsPolling(docs: Doc[]): boolean {
  return docs.some((d) => d.status === "queued" || d.status === "processing");
}

// The server list wins, except that a held (just uploaded) doc it does not list yet is kept.
export function mergeDocs(prev: Doc[], server: Doc[], held: ReadonlySet<string>): Doc[] {
  const listed = new Set(server.map((d) => d.id));
  return [...server, ...prev.filter((d) => held.has(d.id) && !listed.has(d.id))];
}

// `awaiting` holds ids seen while not ready. A doc is auto-selected once, the first time it
// is ready, and then leaves the set so a later deselect sticks. Only ready ids stay selected.
export function nextSelection(
  prev: string[],
  list: Doc[],
  awaiting: ReadonlySet<string>,
): { selected: string[]; awaiting: Set<string> } {
  const next = new Set(awaiting);
  const arrived = list.filter((d) => isReady(d) && next.has(d.id)).map((d) => d.id);
  for (const d of list) if (!isReady(d)) next.add(d.id);
  for (const id of arrived) next.delete(id);
  const ready = new Set(list.filter(isReady).map((d) => d.id));
  const kept = prev.filter((id) => ready.has(id));
  return { selected: [...kept, ...arrived.filter((id) => !kept.includes(id))], awaiting: next };
}

// Ids of the documents that still exist and are ready, in the order of `ids`.
export function restoreSelection(docs: Doc[], ids: string[]): string[] {
  const ready = new Set(docs.filter(isReady).map((d) => d.id));
  return ids.filter((id) => ready.has(id));
}
