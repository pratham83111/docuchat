import { useEffect, useRef } from "react";
import { Source } from "@/lib/api";

export default function SourceSheet({ activeSource }: { activeSource: Source | null }) {
  const sheetRef = useRef<HTMLElement>(null);

  useEffect(() => {
    // on narrow screens the sheet sits below the transcript, so bring it into view
    if (activeSource && window.innerWidth < 1024) {
      sheetRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [activeSource]);

  return (
    <aside aria-label="Source" ref={sheetRef} className="lg:pt-8">
      {activeSource ? (
        <article
          key={`${activeSource.doc_name}-${activeSource.page}-${activeSource.n}`}
          className="rounded-sm bg-paper p-6 shadow-[0_1px_0_var(--rule),0_18px_36px_-18px_rgba(30,34,39,0.35)] lg:sticky lg:top-6"
        >
          <p className="break-words text-sm font-semibold">{activeSource.doc_name}</p>
          <p className="mt-1 text-sm text-ink-soft">
            <span className="swipe">Page {activeSource.page}</span>
          </p>
          <p className="mt-4 max-h-[60vh] overflow-y-auto whitespace-pre-wrap font-serif text-[0.9375rem] leading-[1.7]">
            {activeSource.text}
          </p>
        </article>
      ) : (
        <p className="hidden text-sm text-ink-soft lg:block lg:pt-1">
          The passage behind an answer appears here when you select a number.
        </p>
      )}
    </aside>
  );
}
