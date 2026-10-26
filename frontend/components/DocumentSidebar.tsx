import { Doc } from "@/lib/api";
import { useState } from "react";
import { isReady, isRemovable } from "@/lib/docs";

export default function DocumentSidebar({
  docs,
  docsLoading,
  selected,
  toggle,
  uploading,
  onUpload,
  onRemove,
}: {
  docs: Doc[];
  docsLoading: boolean;
  selected: string[];
  toggle: (id: string) => void;
  uploading: boolean;
  onUpload: (file: File | undefined) => void;
  onRemove: (id: string) => Promise<void>;
}) {
  const [confirmingId, setConfirmingId] = useState<string | null>(null);

  return (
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
            {isRemovable(d) &&
              (confirmingId === d.id ? (
                <div className="flex items-center gap-3 px-2 pb-1 pl-[2.125rem] text-xs">
                  <span className="text-ink-soft">Remove this document?</span>
                  <button
                    type="button"
                    onClick={() => {
                      setConfirmingId(null);
                      void onRemove(d.id);
                    }}
                    className="font-medium text-danger underline underline-offset-2"
                  >
                    Remove
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmingId(null)}
                    className="text-ink-soft underline underline-offset-2 hover:text-ink"
                  >
                    Keep
                  </button>
                </div>
              ) : (
                <div className="px-2 pb-1 pl-[2.125rem]">
                  <button
                    type="button"
                    aria-label={`Remove ${d.name}`}
                    onClick={() => setConfirmingId(d.id)}
                    className="text-xs text-ink-soft underline underline-offset-2 hover:text-ink"
                  >
                    Remove
                  </button>
                </div>
              ))}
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
  );
}
