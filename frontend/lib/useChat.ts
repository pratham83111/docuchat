import { useState } from "react";
import { ModelInfo, Source, streamChat } from "@/lib/api";

type Report = (message: string | null) => void;

export type Message = { role: "user" | "assistant"; text: string; sources?: Source[]; model?: ModelInfo };

export function useChat(chatIds: string[], report: Report) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const [activeSource, setActiveSource] = useState<Source | null>(null);

  async function ask(question: string): Promise<boolean> {
    const q = question.trim();
    if (!q || busy || chatIds.length === 0) return false;
    report(null);
    setActiveSource(null);
    setBusy(true);
    setMessages((m) => [...m, { role: "user", text: q }, { role: "assistant", text: "" }]);
    const patchLast = (fn: (msg: Message) => Message) =>
      setMessages((m) => [...m.slice(0, -1), fn(m[m.length - 1])]);
    // the answer streams on in the background; the caller only needs to know the question was sent
    (async () => {
      try {
        await streamChat(q, chatIds, {
          onSources: (sources) => patchLast((msg) => ({ ...msg, sources })),
          onModel: (model) => patchLast((msg) => ({ ...msg, model })),
          onToken: (token) => patchLast((msg) => ({ ...msg, text: msg.text + token })),
        });
      } catch (e) {
        report(e instanceof Error ? e.message : "Something went wrong");
        setMessages((m) => (m[m.length - 1]?.text === "" ? m.slice(0, -2) : m));
      } finally {
        setBusy(false);
      }
    })();
    return true;
  }

  return { messages, busy, activeSource, setActiveSource, ask };
}
