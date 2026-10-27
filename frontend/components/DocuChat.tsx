"use client";

import { useState } from "react";
import { useChat } from "@/lib/useChat";
import { useDocuments } from "@/lib/useDocuments";
import ChatPanel from "./ChatPanel";
import DocumentSidebar from "./DocumentSidebar";
import SourceSheet from "./SourceSheet";

export default function DocuChat() {
  const [question, setQuestion] = useState("");
  const [error, setError] = useState<string | null>(null);
  const { docs, loading, selected, chatIds, uploading, toggle, upload, remove } = useDocuments(setError);
  const { messages, busy, activeSource, setActiveSource, ask } = useChat(chatIds, setError, () => {});

  const noDocSelected = chatIds.length === 0;

  async function onAsk() {
    if (await ask(question)) setQuestion("");
  }

  return (
    <main className="mx-auto grid w-full max-w-6xl flex-1 gap-x-10 gap-y-6 px-5 pb-6 pt-8 lg:grid-cols-[210px_minmax(0,1fr)_340px]">
      <DocumentSidebar
        docs={docs}
        docsLoading={loading}
        selected={selected}
        toggle={toggle}
        uploading={uploading}
        onUpload={upload}
        onRemove={remove}
      />
      <ChatPanel
        messages={messages}
        question={question}
        setQuestion={setQuestion}
        busy={busy}
        noDocSelected={noDocSelected}
        error={error}
        ask={onAsk}
        setActiveSource={setActiveSource}
      />
      <SourceSheet activeSource={activeSource} />
    </main>
  );
}
