import { useCallback, useRef, useState } from "react";
import {
  ConversationSummary,
  deleteConversation,
  listConversations,
  renameConversation,
} from "@/lib/api";
import { newestFirst } from "@/lib/conversations";

type Report = (message: string | null) => void;

export function useConversations(report: Report) {
  const [items, setItems] = useState<ConversationSummary[]>([]);
  const [loading, setLoading] = useState(true);

  // A rename or delete bumps this, which makes a list request started before it stale.
  const seqRef = useRef(0);

  const refresh = useCallback(async () => {
    const seq = ++seqRef.current;
    try {
      const list = await listConversations();
      if (seq === seqRef.current) setItems(newestFirst(list));
    } catch (e) {
      report(e instanceof Error ? e.message : "Could not load your chats");
    } finally {
      setLoading(false);
    }
  }, [report]);

  async function rename(id: string, title: string) {
    report(null);
    try {
      await renameConversation(id, title);
      seqRef.current++;
      setItems((list) => list.map((c) => (c.id === id ? { ...c, title } : c)));
    } catch (e) {
      report(e instanceof Error ? e.message : "Could not rename the chat");
    }
  }

  // Resolves true when the chat was deleted.
  async function remove(id: string): Promise<boolean> {
    report(null);
    try {
      await deleteConversation(id);
      seqRef.current++;
      setItems((list) => list.filter((c) => c.id !== id));
      return true;
    } catch (e) {
      report(e instanceof Error ? e.message : "Could not delete the chat");
      return false;
    }
  }

  return { items, loading, refresh, rename, remove };
}
