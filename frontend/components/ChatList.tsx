import { useState } from "react";
import { ConversationSummary } from "@/lib/api";
import { MAX_TITLE_LENGTH, cleanTitle } from "@/lib/conversations";

type Mode = { kind: "rename"; id: string; value: string } | { kind: "delete"; id: string };

const actionButton =
  "text-xs text-ink-soft underline underline-offset-2 hover:text-ink disabled:opacity-50";

export default function ChatList({
  items,
  loading,
  busy,
  activeId,
  onOpen,
  onNew,
  onRename,
  onRemove,
}: {
  items: ConversationSummary[];
  loading: boolean;
  // a chat answer is streaming, so switching chats or changing the open one is off
  busy: boolean;
  activeId: string | null;
  onOpen: (id: string) => void;
  onNew: () => void;
  onRename: (id: string, title: string) => Promise<void>;
  onRemove: (id: string) => Promise<void>;
}) {
  // one inline rename or delete confirmation at a time
  const [mode, setMode] = useState<Mode | null>(null);

  async function save(id: string, value: string) {
    const title = cleanTitle(value);
    if (!title) return;
    setMode(null);
    await onRename(id, title);
  }

  return (
    <section aria-label="Chats" className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h2 className="text-sm font-semibold">Chats</h2>
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            setMode(null);
            onNew();
          }}
          className={actionButton}
        >
          New chat
        </button>
      </div>
      <ul className="-mx-2 max-h-64 space-y-0.5 overflow-y-auto">
        {items.map((c) => {
          const active = c.id === activeId;
          const locked = busy && active;
          const editing = mode?.kind === "rename" && mode.id === c.id ? mode : null;
          const confirming = mode?.kind === "delete" && mode.id === c.id;
          return (
            <li key={c.id} className={`rounded px-2 py-1.5 ${active ? "bg-paper" : "hover:bg-paper/70"}`}>
              {editing ? (
                <div className="flex items-center gap-2">
                  <input
                    autoFocus
                    aria-label={`New title for chat "${c.title}"`}
                    value={editing.value}
                    maxLength={MAX_TITLE_LENGTH}
                    onChange={(e) => setMode({ kind: "rename", id: c.id, value: e.target.value })}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") void save(c.id, editing.value);
                      if (e.key === "Escape") setMode(null);
                    }}
                    className="min-w-0 flex-1 rounded border border-ink-soft/50 bg-transparent px-1.5 py-0.5 text-sm focus-visible:outline-2 focus-visible:outline-signal"
                  />
                  <button
                    type="button"
                    disabled={cleanTitle(editing.value) === null}
                    onClick={() => void save(c.id, editing.value)}
                    className="text-xs font-medium text-signal underline underline-offset-2 disabled:opacity-50"
                  >
                    Save
                  </button>
                  <button type="button" onClick={() => setMode(null)} className={actionButton}>
                    Cancel
                  </button>
                </div>
              ) : (
                <>
                  <button
                    type="button"
                    title={c.title}
                    aria-current={active ? "true" : undefined}
                    disabled={busy}
                    onClick={() => {
                      setMode(null);
                      onOpen(c.id);
                    }}
                    className="block w-full truncate text-left text-sm disabled:cursor-default"
                  >
                    {c.title}
                  </button>
                  {confirming ? (
                    <div className="mt-0.5 flex items-center gap-3 text-xs">
                      <span className="text-ink-soft">Delete this chat?</span>
                      <button
                        type="button"
                        disabled={locked}
                        onClick={() => {
                          setMode(null);
                          void onRemove(c.id);
                        }}
                        className="font-medium text-danger underline underline-offset-2 disabled:opacity-50"
                      >
                        Delete
                      </button>
                      <button type="button" onClick={() => setMode(null)} className={actionButton}>
                        Keep
                      </button>
                    </div>
                  ) : (
                    <div className="mt-0.5 flex items-center gap-3">
                      <button
                        type="button"
                        aria-label={`Rename chat "${c.title}"`}
                        disabled={locked}
                        onClick={() => setMode({ kind: "rename", id: c.id, value: c.title })}
                        className={actionButton}
                      >
                        Rename
                      </button>
                      <button
                        type="button"
                        aria-label={`Delete chat "${c.title}"`}
                        disabled={locked}
                        onClick={() => setMode({ kind: "delete", id: c.id })}
                        className={actionButton}
                      >
                        Delete
                      </button>
                    </div>
                  )}
                </>
              )}
            </li>
          );
        })}
        {loading && <li className="px-2 text-sm text-ink-soft">Loading chats…</li>}
        {!loading && items.length === 0 && (
          <li className="px-2 text-sm text-ink-soft">Your chats appear here after your first question.</li>
        )}
      </ul>
    </section>
  );
}
