import { Fragment } from "react";

export default function CitedText({ text, onCite }: { text: string; onCite: (n: number) => void }) {
  const parts = text.replace(/[  ]/g, " ").split(/(\*\*[^*]+\*\*|[[【]\d+[\]】])/g);
  return (
    <>
      {parts.map((part, i) => {
        const bold = /^\*\*([^*]+)\*\*$/.exec(part);
        if (bold) return <strong key={i}>{bold[1]}</strong>;
        const m = /^[[【](\d+)[\]】]$/.exec(part);
        if (!m) return <Fragment key={i}>{part}</Fragment>;
        return (
          <button
            key={i}
            onClick={() => onCite(Number(m[1]))}
            aria-label={`Show source ${m[1]}`}
            className="mx-0.5 -translate-y-px rounded-sm bg-highlighter px-1.5 font-sans text-xs font-semibold text-on-mark hover:brightness-95"
          >
            {m[1]}
          </button>
        );
      })}
    </>
  );
}
