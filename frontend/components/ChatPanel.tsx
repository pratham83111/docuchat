import { useEffect, useRef } from "react";
import { Source } from "@/lib/api";
import { visibleSources } from "@/lib/citations";
import type { Message } from "@/lib/useChat";
import CitedText from "./CitedText";

export default function ChatPanel({
  messages,
  question,
  setQuestion,
  busy,
  noDocSelected,
  error,
  ask,
  setActiveSource,
}: {
  messages: Message[];
  question: string;
  setQuestion: (value: string) => void;
  busy: boolean;
  noDocSelected: boolean;
  error: string | null;
  ask: () => void;
  setActiveSource: (source: Source | null) => void;
}) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  const started = messages.length > 0;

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
                  {m.text && m.model?.fallback && (
                    <p className="mt-3 font-sans text-xs text-ink-soft">
                      Answered by a backup model ({m.model.name}) because the main one is busy.
                    </p>
                  )}
                  {m.text && m.sources && m.sources.length > 0 && (
                    <ul className="mt-4 flex flex-wrap gap-x-4 gap-y-1 font-sans text-sm text-ink-soft">
                      {visibleSources(m.sources, m.text).map((s) => (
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
  );
}
