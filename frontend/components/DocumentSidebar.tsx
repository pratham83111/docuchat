import { Doc } from "@/lib/api";
import { isReady } from "@/lib/docs";

export default function DocumentSidebar({
  docs,
  docsLoading,
  selected,
  toggle,
  uploading,
  onUpload,
}: {
  docs: Doc[];
  docsLoading: boolean;
  selected: string[];
  toggle: (id: string) => void;
  uploading: boolean;
  onUpload: (file: File | undefined) => void;
}) {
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
