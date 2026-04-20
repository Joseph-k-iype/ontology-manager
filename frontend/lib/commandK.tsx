"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { searchApi, type PaletteHit } from "@/lib/api";

/**
 * Global ⌘K / Ctrl-K command palette.
 *
 * - Cmd/Ctrl-K toggles it from anywhere.
 * - Typing queries /api/v1/search/palette with a 120ms debounce.
 * - Enter jumps the router to the most relevant route for the hit.
 * - Esc closes.
 */
export function CommandK() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<PaletteHit[]>([]);
  const [cursor, setCursor] = useState(0);
  const [loading, setLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      const isToggle =
        (ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "k";
      if (isToggle) {
        ev.preventDefault();
        setOpen((v) => !v);
      } else if (ev.key === "Escape" && open) {
        setOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  useEffect(() => {
    if (open) {
      setQ("");
      setHits([]);
      setCursor(0);
      queueMicrotask(() => inputRef.current?.focus());
    }
  }, [open]);

  useEffect(() => {
    if (!open || q.trim().length === 0) {
      setHits([]);
      return;
    }
    const handle = window.setTimeout(async () => {
      setLoading(true);
      try {
        const rows = await searchApi.palette(q, 20);
        setHits(rows);
        setCursor(0);
      } finally {
        setLoading(false);
      }
    }, 120);
    return () => window.clearTimeout(handle);
  }, [q, open]);

  const jump = useCallback(
    (hit: PaletteHit) => {
      setOpen(false);
      const slug = hit.ontologySlug;
      if (hit.kind === "ontology" && slug) {
        router.push(`/ontologies/${slug}/canvas` as never);
      } else if (slug) {
        router.push(
          `/ontologies/${slug}/canvas?focus=${encodeURIComponent(hit.iri)}` as never,
        );
      } else {
        router.push("/atlas" as never);
      }
    },
    [router],
  );

  const grouped = useMemo(() => {
    const g: Record<string, PaletteHit[]> = {};
    for (const h of hits) {
      const key = h.kind;
      (g[key] ||= []).push(h);
    }
    return g;
  }, [hits]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-ink/40 pt-[12vh]"
      onClick={() => setOpen(false)}
    >
      <div
        className="w-[min(640px,92vw)] overflow-hidden border border-ink/15 bg-parchment shadow-xl"
        onClick={(ev) => ev.stopPropagation()}
      >
        <div className="flex items-center gap-3 border-b border-ink/10 px-5 py-4">
          <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-ember">
            ⌘K
          </span>
          <input
            ref={inputRef}
            value={q}
            onChange={(ev) => setQ(ev.target.value)}
            onKeyDown={(ev) => {
              if (ev.key === "ArrowDown") {
                ev.preventDefault();
                setCursor((c) => Math.min(c + 1, hits.length - 1));
              } else if (ev.key === "ArrowUp") {
                ev.preventDefault();
                setCursor((c) => Math.max(c - 1, 0));
              } else if (ev.key === "Enter" && hits[cursor]) {
                ev.preventDefault();
                jump(hits[cursor]);
              }
            }}
            placeholder="Search classes, concepts, individuals, ontologies…"
            className="flex-1 bg-transparent font-display text-lg text-ink placeholder:text-ink/40 focus:outline-none"
          />
          {loading && (
            <span className="font-mono text-[11px] text-ink/40">…</span>
          )}
        </div>
        <div className="max-h-[50vh] overflow-y-auto">
          {hits.length === 0 && q.trim().length > 0 && !loading && (
            <div className="px-5 py-10 text-center text-sm text-ink/50">
              Nothing matches “{q}”.
            </div>
          )}
          {hits.length === 0 && q.trim().length === 0 && (
            <div className="px-5 py-10 text-center text-sm text-ink/40">
              Start typing to search across every ontology in this workspace.
            </div>
          )}
          {Object.entries(grouped).map(([kind, rows]) => (
            <div key={kind} className="py-2">
              <div className="eyebrow px-5 pb-2 text-[10px]">{kind}</div>
              <ul>
                {rows.map((hit) => {
                  const idx = hits.indexOf(hit);
                  const active = idx === cursor;
                  return (
                    <li key={`${hit.iri}:${idx}`}>
                      <button
                        onMouseEnter={() => setCursor(idx)}
                        onClick={() => jump(hit)}
                        className={`grid w-full grid-cols-[1fr_auto] items-baseline gap-6 px-5 py-2 text-left transition-colors ${
                          active
                            ? "bg-parchment-deep/70 text-ink"
                            : "text-ink/80 hover:bg-parchment-deep/40"
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="truncate font-display text-base">
                            {hit.label}
                          </div>
                          <div className="truncate font-mono text-[11px] text-ink/50">
                            {hit.iri}
                          </div>
                        </div>
                        <span className="font-mono text-[11px] text-ink/50">
                          {hit.subtitle ?? ""}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>
        <div className="border-t border-ink/10 px-5 py-3 text-[11px] text-ink/40">
          <span className="font-mono">↑↓</span> navigate ·{" "}
          <span className="font-mono">↵</span> jump ·{" "}
          <span className="font-mono">esc</span> close
        </div>
      </div>
    </div>
  );
}
