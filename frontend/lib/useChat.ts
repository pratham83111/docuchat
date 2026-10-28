import { useRef, useState } from "react";
import { ModelInfo, Source, getConversation, streamChat } from "@/lib/api";

type Report = (message: string | null) => void;

export type Message = { role: "user" | "assistant"; text: string; sources?: Source[]; model?: ModelInfo };

export function useChat(chatIds: string[], report: Report, onSaved: () => void) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const [activeSource, setActiveSource] = useState<Source | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(null);
  // the latest open or reset that counts, so a slower earlier load is ignored
  const loadSeqRef = useRef(0);

  async function ask(question: string): Promise<boolean> {
    const q = question.trim();
    if (!q || busy || chatIds.length === 0) return false;
    report(null);
    // a pending open() must not land on top of this turn
    loadSeqRef.current++;
    setActiveSource(null);
    setBusy(true);
    setMessages((m) => [...m, { role: "user", text: q }, { role: "assistant", text: "" }]);
    const patchLast = (fn: (msg: Message) => Message) =>
      setMessages((m) => (m.length === 0 ? m : [...m.slice(0, -1), fn(m[m.length - 1])]));
    // the answer streams on in the background; the caller only needs to know the question was sent
    let startedNew = false;
    (async () => {
      try {
        await streamChat(
          q,
          chatIds,
          {
            onConversation: (info) => {
              // a new chat is saved only once its answer completes, so remember it may need undoing
              startedNew = info.new;
              setConversationId(info.id);
            },
            onSources: (sources) => patchLast((msg) => ({ ...msg, sources })),
            onModel: (model) => patchLast((msg) => ({ ...msg, model })),
            onToken: (token) => patchLast((msg) => ({ ...msg, text: msg.text + token })),
          },
          { conversationId },
        );
        onSaved();
      } catch (e) {
        if (startedNew) setConversationId(null);
        report(e instanceof Error ? e.message : "Something went wrong");
        setMessages((m) => (m[m.length - 1]?.text === "" ? m.slice(0, -2) : m));
      } finally {
        setBusy(false);
      }
    })();
    return true;
  }

  // Loads a saved chat. Returns its doc ids, or null when ignored (busy, superseded) or failed.
  async function open(id: string): Promise<string[] | null> {
    if (busy) return null;
    const seq = ++loadSeqRef.current;
    try {
      const detail = await getConversation(id);
      if (seq !== loadSeqRef.current) return null;
      report(null);
      setMessages(
        detail.messages.map((m) => ({
          role: m.role,
          text: m.content,
          ...(m.sources ? { sources: m.sources } : {}),
          ...(m.model ? { model: m.model } : {}),
        })),
      );
      setConversationId(detail.id);
      setActiveSource(null);
      return detail.doc_ids;
    } catch (e) {
      if (seq === loadSeqRef.current) report(e instanceof Error ? e.message : "Could not open the chat");
      return null;
    }
  }

  function reset() {
    if (busy) return;
    loadSeqRef.current++;
    setMessages([]);
    setConversationId(null);
    setActiveSource(null);
  }

  return { messages, busy, activeSource, setActiveSource, ask, conversationId, open, reset };
}
