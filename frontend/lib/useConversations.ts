import { useCallback, useState } from "react";
import {
  ConversationSummary,
  deleteConversation,
  listConversations,
  renameConversation,
} from "@/lib/api";

type Report = (message: string | null) => void;

export function useConversations(report: Report) {
  const [items, setItems] = useState<ConversationSummary[]>([]);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const list = await listConversations();
      setItems([...list].sort((a, b) => b.updated_at.localeCompare(a.updated_at)));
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
      setItems((list) => list.map((c) => (c.id === id ? { ...c, title } : c)));
    } catch (e) {
      report(e instanceof Error ? e.message : "Could not rename the chat");
    }
  }

  async function remove(id: string) {
    report(null);
    try {
      await deleteConversation(id);
      setItems((list) => list.filter((c) => c.id !== id));
    } catch (e) {
      report(e instanceof Error ? e.message : "Could not delete the chat");
    }
  }

  return { items, loading, refresh, rename, remove };
}
