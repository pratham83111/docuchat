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

  // Bumped by every list request, so only the newest one may apply its result.
  const refreshSeqRef = useRef(0);
  // Bumped by every rename or delete, so a list request started before one is stale.
  const mutationSeqRef = useRef(0);

  const refresh = useCallback(async () => {
    const seq = ++refreshSeqRef.current;
    const mutation = mutationSeqRef.current;
    try {
      const list = await listConversations();
      if (seq === refreshSeqRef.current && mutation === mutationSeqRef.current) {
        setItems(newestFirst(list));
      }
    } catch (e) {
      report(e instanceof Error ? e.message : "Could not load your chats");
    } finally {
      setLoading(false);
    }
  }, [report]);

  // Resolves true when the chat was renamed.
  async function rename(id: string, title: string): Promise<boolean> {
    report(null);
    try {
      await renameConversation(id, title);
      mutationSeqRef.current++;
      setItems((list) => list.map((c) => (c.id === id ? { ...c, title } : c)));
      return true;
    } catch (e) {
      report(e instanceof Error ? e.message : "Could not rename the chat");
      return false;
    }
  }

  // Resolves true when the chat was deleted.
  async function remove(id: string): Promise<boolean> {
    report(null);
    try {
      await deleteConversation(id);
      mutationSeqRef.current++;
      setItems((list) => list.filter((c) => c.id !== id));
      return true;
    } catch (e) {
      report(e instanceof Error ? e.message : "Could not delete the chat");
      return false;
    }
  }

  return { items, loading, refresh, rename, remove };
}
