"use client";

import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { Doc, Source, listDocs, streamChat, uploadDoc } from "@/lib/api";
import { isReady, mergeDocs, needsPolling, nextSelection } from "@/lib/docs";

type Message = { role: "user" | "assistant"; text: string; sources?: Source[] };

// Models occasionally emit full-width brackets (【1】) instead of [1], markdown bold, and
// narrow no-break spaces that render as cramped gaps in the serif face.
const CITATION = /[[【](\d+)[\]】]/g;

function citedNumbers(text: string): Set<number> {
  return new Set([...text.matchAll(CITATION)].map((m) => Number(m[1])));
}

function CitedText({ text, onCite }: { text: string; onCite: (n: number) => void }) {
  const parts = text.replace(/[  ]/g, " ").split(/(\*\*[^*]+\*\*|[[【]\d+[\]】])/g);
  return (
    <>
      {parts.map((part, i) => {
        const bold = /^\*\*([^*]+)\*\*$/.exec(part);
        if (bold) return <strong key={i}>{bold[1]}</strong>;
        const m = /^[[【](\d+)[\]】]$/.exec(part);
        if (!m) return <Fragment key={i}>{part}</Fragment>;
        return (
          <button
            key={i}
            onClick={() => onCite(Number(m[1]))}
            aria-label={`Show source ${m[1]}`}
            className="mx-0.5 -translate-y-px rounded-sm bg-highlighter px-1.5 font-sans text-xs font-semibold text-on-mark hover:brightness-95"
          >
            {m[1]}
          </button>
        );
      })}
    </>
  );
}

export default function DocuChat() {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [docsLoading, setDocsLoading] = useState(true);
  const [selected, setSelected] = useState<string[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeSource, setActiveSource] = useState<Source | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  const sheetRef = useRef<HTMLElement>(null);

  // Ids seen while not ready, for auto-select (see nextSelection).
  const awaitingRef = useRef(new Set<string>());
  // Uploaded docs a stale list may not include yet, and the latest list request that counts.
  const heldRef = useRef(new Set<string>());
  const seqRef = useRef(0);
  const inFlightRef = useRef(false);
  const docsRef = useRef<Doc[]>([]);
  const selectedRef = useRef<string[]>([]);

  const applyList = useCallback((list: Doc[]) => {
    const merged = mergeDocs(docsRef.current, list, heldRef.current);
    // only lists requested after an upload reach here, so a doc still missing is really gone
    heldRef.current.clear();
    const r = nextSelection(selectedRef.current, merged, awaitingRef.current);
    awaitingRef.current = r.awaiting;
    docsRef.current = merged;
    setDocs(merged);
    setSelected(r.selected);
  }, []);

  const polling = needsPolling(docs);

  useEffect(() => {
    selectedRef.current = selected;
  }, [selected]);

  useEffect(() => {
    let cancelled = false;
    const seq = ++seqRef.current;
    listDocs()
      .then((list) => {
        if (cancelled || seq !== seqRef.current) return;
        applyList(list);
        const first = list.filter(isReady).slice(0, 1).map((d) => d.id);
        selectedRef.current = first;
        setSelected(first);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not reach the server");
      })
      .finally(() => {
        if (!cancelled) setDocsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [applyList]);

  useEffect(() => {
    if (!polling) return;
    let cancelled = false;
    const timer = setInterval(async () => {
      if (inFlightRef.current) return;
      inFlightRef.current = true;
      // an upload bumps seqRef, which makes a request started before it stale
      const seq = seqRef.current;
      try {
        const list = await listDocs();
        if (!cancelled && seq === seqRef.current) applyList(list);
      } catch {
        // keep the last known list and try again on the next tick
      } finally {
        if (!cancelled) inFlightRef.current = false;
      }
    }, 3000);
    return () => {
      cancelled = true;
      inFlightRef.current = false;
      clearInterval(timer);
    };
  }, [polling, applyList]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  useEffect(() => {
    // on narrow screens the sheet sits below the transcript, so bring it into view
    if (activeSource && window.innerWidth < 1024) {
      sheetRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [activeSource]);

  async function onUpload(file: File | undefined) {
    if (!file) return;
    setError(null);
    setUploading(true);
    try {
      const doc = await uploadDoc(file);
      // requests started before this point may predate the upload, so ignore them
      seqRef.current++;
      awaitingRef.current.add(doc.id);
      heldRef.current.add(doc.id);
      const next = [
        ...docsRef.current.filter((d) => d.id !== doc.id),
        { id: doc.id, name: doc.name, is_sample: false, status: doc.status, error: null },
      ];
      docsRef.current = next;
      setDocs(next);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  const chatIds = selected.filter((id) => docs.some((d) => d.id === id && isReady(d)));

  async function ask() {
    const q = question.trim();
    if (!q || busy || chatIds.length === 0) return;
    setError(null);
    setQuestion("");
    setActiveSource(null);
    setBusy(true);
    setMessages((m) => [...m, { role: "user", text: q }, { role: "assistant", text: "" }]);
    const patchLast = (fn: (msg: Message) => Message) =>
      setMessages((m) => [...m.slice(0, -1), fn(m[m.length - 1])]);
    try {
      await streamChat(q, chatIds, {
        onSources: (sources) => patchLast((msg) => ({ ...msg, sources })),
        onToken: (token) => patchLast((msg) => ({ ...msg, text: msg.text + token })),
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong");
      setMessages((m) => (m[m.length - 1]?.text === "" ? m.slice(0, -2) : m));
    } finally {
      setBusy(false);
    }
  }

  const toggle = (id: string) =>
    setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

  const started = messages.length > 0;
  const noDocSelected = chatIds.length === 0;

  const form = (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        ask();
      }}
      className="flex items-center gap-2 rounded-lg border border-rule bg-paper p-1.5 shadow-sm focus-within:border-signal"
    >
      <label htmlFor="question" className="sr-only">
        Your question
      </label>
      <input
        id="question"
        value={question}
        onChange={(e) => setQuestion(e.target.value)}
        maxLength={1000}
        autoComplete="off"
        placeholder={noDocSelected ? "Select a document first" : "Ask about your documents"}
        className="min-w-0 flex-1 bg-transparent px-3 py-2.5 text-base outline-none placeholder:text-ink-soft/70"
      />
      <button
        type="submit"
        disabled={busy || !question.trim() || noDocSelected}
        className="rounded-md bg-signal px-4 py-2.5 text-sm font-semibold text-on-signal transition-opacity disabled:opacity-35"
      >
        Ask
      </button>
    </form>
  );

  return (
    <main className="mx-auto grid w-full max-w-6xl flex-1 gap-x-10 gap-y-6 px-5 pb-6 pt-8 lg:grid-cols-[210px_minmax(0,1fr)_340px]">
      <aside aria-label="Documents" className="space-y-4">
        <h2 className="text-sm font-semibold">Documents</h2>
        <ul className="-mx-2 space-y-0.5">
          {docs.map((d) => (
            <li key={d.id}>
              <label className="flex cursor-pointer items-start gap-2.5 rounded px-2 py-1.5 text-sm hover:bg-paper/70">
                <input
                  type="checkbox"
                  checked={selected.includes(d.id)}
                  disabled={!isReady(d)}
                  onChange={() => toggle(d.id)}
                  className="check mt-0.5 shrink-0"
                />
                <span className="min-w-0 break-words">
                  {d.name}
                  {d.is_sample && <span className="ml-1.5 text-xs text-ink-soft">sample</span>}
                  {(d.status === "queued" || d.status === "processing") && (
                    <span className="block text-xs text-ink-soft">Processing…</span>
                  )}
                  {d.status === "failed" && (
                    <span className="block text-xs text-danger">
                      Could not process: {d.error ?? "unknown error"}
                    </span>
                  )}
                </span>
              </label>
            </li>
          ))}
          {docsLoading && <li className="px-2 text-sm text-ink-soft">Loading documents…</li>}
          {!docsLoading && docs.length === 0 && (
            <li className="px-2 text-sm text-ink-soft">Nothing here yet. Add a PDF to begin.</li>
          )}
        </ul>
        <label className="block cursor-pointer rounded-md border border-dashed border-ink-soft/50 px-3 py-3 text-sm font-medium transition-colors hover:border-signal hover:text-signal focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-signal">
          {uploading ? "Uploading…" : "Add a PDF"}
          <span className="mt-0.5 block text-xs font-normal text-ink-soft">
            Text PDFs up to 10 MB
          </span>
          <input
            type="file"
            accept="application/pdf"
            className="sr-only"
            disabled={uploading}
            onChange={(e) => {
              onUpload(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </label>
      </aside>

      <section className="flex min-w-0 flex-col" aria-label="Conversation">
        {started ? (
          <>
            <div className="flex-1 space-y-10 pb-6" aria-live="polite">
              {messages.map((m, i) =>
                m.role === "user" ? (
                  <h2 key={i} className="max-w-[40ch] font-serif text-2xl font-semibold leading-snug">
                    {m.text}
                  </h2>
                ) : (
                  <div key={i} className="max-w-[66ch] font-serif text-[1.0625rem] leading-[1.75]">
                    {m.text ? (
                      <p className="whitespace-pre-wrap">
                        <CitedText
                          text={m.text}
                          onCite={(n) => setActiveSource(m.sources?.find((s) => s.n === n) ?? null)}
                        />
                      </p>
                    ) : (
                      <p className="font-sans text-sm text-ink-soft">Reading your documents…</p>
                    )}
                    {m.text && m.sources && m.sources.length > 0 && (
                      <ul className="mt-4 flex flex-wrap gap-x-4 gap-y-1 font-sans text-sm text-ink-soft">
                        {m.sources
                          .filter((s) => {
                            // list only what the answer cites; fall back to all if it cites nothing
                            const cited = citedNumbers(m.text);
                            return cited.size === 0 || cited.has(s.n);
                          })
                          .map((s) => (
                          <li key={s.n}>
                            <button
                              onClick={() => setActiveSource(s)}
                              className="underline decoration-rule underline-offset-4 hover:text-ink hover:decoration-highlighter hover:decoration-2"
                            >
                              {s.n} {s.doc_name}, page {s.page}
                            </button>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ),
              )}
              <div ref={bottomRef} />
            </div>
            {error && (
              <p role="alert" className="pb-3 text-sm text-danger">
                {error}
              </p>
            )}
            <div className="sticky bottom-0 -mx-2 bg-desk/90 px-2 pb-2 pt-3 backdrop-blur">{form}</div>
          </>
        ) : (
          <div className="flex flex-1 flex-col justify-center gap-6 py-10 lg:py-24">
            <div className="space-y-3">
              <h1 className="font-serif text-4xl font-semibold leading-tight tracking-tight sm:text-5xl">
                Ask your documents
              </h1>
              <p className="max-w-[48ch] text-ink-soft">
                Tick one or more PDFs, then ask a question. Each answer carries a highlighted number
                that opens the exact passage it came from.
              </p>
            </div>
            <div className="max-w-[40rem]">{form}</div>
            {error && (
              <p role="alert" className="text-sm text-danger">
                {error}
              </p>
            )}
          </div>
        )}
      </section>

      <aside aria-label="Source" ref={sheetRef} className="lg:pt-8">
        {activeSource ? (
          <article
            key={`${activeSource.doc_name}-${activeSource.page}-${activeSource.n}`}
            className="rounded-sm bg-paper p-6 shadow-[0_1px_0_var(--rule),0_18px_36px_-18px_rgba(30,34,39,0.35)] lg:sticky lg:top-6"
          >
            <p className="break-words text-sm font-semibold">{activeSource.doc_name}</p>
            <p className="mt-1 text-sm text-ink-soft">
              <span className="swipe">Page {activeSource.page}</span>
            </p>
            <p className="mt-4 max-h-[60vh] overflow-y-auto whitespace-pre-wrap font-serif text-[0.9375rem] leading-[1.7]">
              {activeSource.text}
            </p>
          </article>
        ) : (
          <p className="hidden text-sm text-ink-soft lg:block lg:pt-1">
            The passage behind an answer appears here when you select a number.
          </p>
        )}
      </aside>
    </main>
  );
}
