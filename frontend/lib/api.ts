import { tokenCache } from "./auth-client";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type DocStatus = "queued" | "processing" | "ready" | "failed";
export type Doc = {
  id: string;
  name: string;
  is_sample: boolean;
  status: DocStatus;
  error: string | null;
};
export type ModelInfo = { name: string; fallback: boolean };
export type Source = { n: number; doc_name: string; page: number; text: string };

export type ConversationSummary = { id: string; title: string; updated_at: string; doc_ids: string[] };
export type ConversationMessage = {
  role: "user" | "assistant";
  content: string;
  sources: Source[] | null;
  model: ModelInfo | null;
};
export type ConversationDetail = { id: string; title: string; doc_ids: string[]; messages: ConversationMessage[] };
export type ConversationInfo = { id: string; title: string; new: boolean };

export type EvalResults = {
  n_questions: number;
  retrieval: { k: number; hit_rate: number; mrr: number };
  answers: {
    faithfulness: number;
    relevance: number;
    refusal_rate?: number;
    n_judged?: number;
    n_judge_failures?: number;
  };
  answer_model?: string;
  judge_model?: string;
  generated_at: string;
};

// A string detail is shown as is, including the quota sentences on a 429. A 429 without one
// comes from the burst limiter.
async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") return body.detail;
  } catch {}
  if (res.status === 429) return "Rate limit reached. Please try again later.";
  return `Request failed (${res.status})`;
}

async function authorizedFetch(path: string, init: RequestInit | undefined): Promise<Response> {
  const headers = new Headers(init?.headers);
  headers.set("Authorization", `Bearer ${await tokenCache.get()}`);
  return fetch(`${API_URL}${path}`, { ...init, headers });
}

// Sends the session's bearer token. A 401 usually means the cached token went stale (for
// example after signing in), so it clears the cache and retries once with a fresh token.
export async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  const res = await authorizedFetch(path, init);
  if (res.status !== 401) return res;
  tokenCache.clear();
  return authorizedFetch(path, init);
}

export async function listDocs(): Promise<Doc[]> {
  const res = await apiFetch("/docs-list");
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.json();
}

export async function uploadDoc(file: File): Promise<{ id: string; name: string; status: DocStatus }> {
  const form = new FormData();
  form.append("file", file);
  const res = await apiFetch("/upload", { method: "POST", body: form });
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.json();
}

// Resolves on 204, and on 404 (already removed, e.g. a double click). Other failures carry a
// sentence in `detail`.
export async function deleteDoc(id: string): Promise<void> {
  const res = await apiFetch(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (res.status === 404) return;
  if (!res.ok) throw new Error(await errorMessage(res));
}

export async function listConversations(): Promise<ConversationSummary[]> {
  const res = await apiFetch("/conversations");
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.json();
}

export async function getConversation(id: string): Promise<ConversationDetail> {
  const res = await apiFetch(`/conversations/${encodeURIComponent(id)}`);
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.json();
}

export async function renameConversation(id: string, title: string): Promise<void> {
  const res = await apiFetch(`/conversations/${encodeURIComponent(id)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new Error(await errorMessage(res));
}

// Resolves on 204, and on 404 (already removed).
export async function deleteConversation(id: string): Promise<void> {
  const res = await apiFetch(`/conversations/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (res.status === 404) return;
  if (!res.ok) throw new Error(await errorMessage(res));
}

export async function getEval(): Promise<EvalResults | null> {
  const res = await fetch(`${API_URL}/eval`);
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.json();
}

type ChatHandlers = {
  onConversation: (info: ConversationInfo) => void;
  onSources: (sources: Source[]) => void;
  onModel: (info: ModelInfo) => void;
  onToken: (token: string) => void;
};

// The chat endpoint is a POST that streams server-sent events, so EventSource can't be used.
export async function streamChat(
  question: string,
  docIds: string[],
  { onConversation, onSources, onModel, onToken }: ChatHandlers,
  { signal, conversationId }: { signal?: AbortSignal; conversationId?: string | null } = {},
): Promise<void> {
  const res = await apiFetch("/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      question,
      doc_ids: docIds,
      ...(conversationId ? { conversation_id: conversationId } : {}),
    }),
    signal,
  });
  if (!res.ok || !res.body) throw new Error(await errorMessage(res));

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const raw = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      const event = /^event: (.*)$/m.exec(raw)?.[1];
      const data = /^data: (.*)$/m.exec(raw)?.[1];
      if (!event || data === undefined) continue;
      if (event === "conversation") onConversation(JSON.parse(data));
      else if (event === "sources") onSources(JSON.parse(data));
      else if (event === "model") onModel(JSON.parse(data));
      else if (event === "token") onToken(JSON.parse(data));
      else if (event === "error") throw new Error(JSON.parse(data));
    }
  }
}
