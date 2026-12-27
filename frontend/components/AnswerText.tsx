"use client";

import type { Citation } from "@/lib/api";

/** Renders answer text and turns [n] markers into clickable citation chips. */
export function AnswerText({
  text,
  citations,
  onCite,
}: {
  text: string;
  citations: Citation[] | null;
  onCite: (c: Citation) => void;
}) {
  const byRef = new Map((citations ?? []).map((c) => [c.ref, c]));
  const parts = text.split(/(\[\d+\])/g);

  return (
    <div className="whitespace-pre-wrap leading-relaxed">
      {parts.map((part, i) => {
        const match = part.match(/^\[(\d+)\]$/);
        const citation = match ? byRef.get(Number(match[1])) : undefined;
        if (!citation) return <span key={i}>{part}</span>;
        return (
          <button
            key={i}
            onClick={() => onCite(citation)}
            title={`${citation.filename}, page ${citation.page}`}
            className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded bg-amber-100 px-1 align-text-top text-xs font-medium text-amber-900 hover:bg-amber-200"
          >
            {citation.ref}
          </button>
        );
      })}
    </div>
  );
}
