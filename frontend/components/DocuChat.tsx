"use client";

import { useEffect, useRef, useState } from "react";
import { restoreSelection } from "@/lib/docs";
import { useChat } from "@/lib/useChat";
import { useConversations } from "@/lib/useConversations";
import { useDocuments } from "@/lib/useDocuments";
import ChatList from "./ChatList";
import ChatPanel from "./ChatPanel";
import DocumentSidebar from "./DocumentSidebar";
import SourceSheet from "./SourceSheet";

export default function DocuChat() {
  const [question, setQuestion] = useState("");
  const [error, setError] = useState<string | null>(null);
  const { docs, loading, selected, chatIds, uploading, toggle, select, upload, remove } = useDocuments(setError);
  const conversations = useConversations(setError);
  const { refresh } = conversations;
  const chat = useChat(chatIds, setError, refresh);
  const { messages, busy, activeSource, setActiveSource, ask } = chat;

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // the latest values, for code that resumes after an await
  const currentIdRef = useRef<string | null>(null);
  const busyRef = useRef(false);
  useEffect(() => {
    currentIdRef.current = chat.conversationId;
    busyRef.current = busy;
  });

  const noDocSelected = chatIds.length === 0;

  async function onAsk() {
    if (await ask(question)) setQuestion("");
  }

  async function onOpenChat(id: string) {
    // the saved document ids cannot be matched until the documents are known
    if (loading) return;
    const ids = await chat.open(id);
    if (ids) select(restoreSelection(docs, ids));
  }

  async function onRemoveChat(id: string) {
    if (!(await conversations.remove(id))) return;
    // the user may have opened another chat or asked a question while the delete was pending
    if (id === currentIdRef.current && !busyRef.current) chat.reset();
  }

  return (
    <main className="mx-auto grid w-full max-w-6xl flex-1 gap-x-10 gap-y-6 px-5 pb-6 pt-8 lg:grid-cols-[210px_minmax(0,1fr)_340px]">
      <div className="space-y-8">
        <ChatList
          items={conversations.items}
          loading={conversations.loading}
          busy={busy}
          docsLoading={loading}
          activeId={chat.conversationId}
          onOpen={onOpenChat}
          onNew={chat.reset}
          onRename={conversations.rename}
          onRemove={onRemoveChat}
        />
        <DocumentSidebar
          docs={docs}
          docsLoading={loading}
          selected={selected}
          toggle={toggle}
          uploading={uploading}
          onUpload={upload}
          onRemove={remove}
        />
      </div>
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
