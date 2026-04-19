"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  alignmentsApi,
  api,
  type Alignment,
  type AlignmentCandidate,
  type OntologySummary,
  type SuggestionRow,
} from "@/lib/api";

const KINDS: Alignment["kind"][] = [
  "equivalentClass",
  "subClassOf",
  "exactMatch",
  "closeMatch",
  "relatedMatch",
];

const KIND_GLYPH: Record<Alignment["kind"], string> = {
  equivalentClass: "≡",
  subClassOf: "⊑",
  exactMatch: "⇌",
  closeMatch: "≈",
  relatedMatch: "↔",
};

const STATUS_COLOR: Record<Alignment["status"], string> = {
  suggested: "var(--al-amber)",
  accepted: "var(--al-teal)",
  rejected: "var(--al-rust)",
};

export default function AlignmentsPage() {
  const qc = useQueryClient();

  const ontologies = useQuery({
    queryKey: ["ontologies"],
    queryFn: api.listOntologies,
  });

  const [sourceSlug, setSourceSlug] = useState("");
  const [targetSlug, setTargetSlug] = useState("");
  const [kind, setKind] = useState<Alignment["kind"]>("exactMatch");
  const [activeRow, setActiveRow] = useState(0);
  const [activeCandidate, setActiveCandidate] = useState(0);
  const [message, setMessage] = useState<string | null>(null);
  const [suggestions, setSuggestions] = useState<SuggestionRow[]>([]);

  const hubs = (ontologies.data ?? []).filter((o) => o.role === "hub");
  const spokes = (ontologies.data ?? []).filter((o) => o.role !== "hub");

  const existing = useQuery({
    queryKey: ["alignments", sourceSlug, targetSlug],
    queryFn: () => alignmentsApi.list(sourceSlug, targetSlug),
    enabled: !!sourceSlug && !!targetSlug,
  });

  const runEmbed = useMutation({
    mutationFn: (slug: string) => alignmentsApi.embed(slug),
    onSuccess: (r) =>
      setMessage(
        `Embedded ${r.classesEmbedded}/${r.classesTotal} classes for ${r.slug} (${r.classesSkipped} cached).`,
      ),
    onError: (e: Error) => setMessage(`Embed failed: ${e.message}`),
  });

  const runSuggest = useMutation({
    mutationFn: () =>
      alignmentsApi.suggestions({
        source: sourceSlug,
        target: targetSlug,
        topK: 10,
        shortlistK: 20,
        classLimit: 25,
      }),
    onSuccess: (r) => {
      setSuggestions(r.items);
      setActiveRow(0);
      setActiveCandidate(0);
      setMessage(
        r.items.length === 0
          ? "No suggestions. Embed classes on both ontologies first."
          : `Loaded ${r.items.length} source classes.`,
      );
    },
    onError: (e: Error) => setMessage(`Suggest failed: ${e.message}`),
  });

  const accept = useMutation({
    mutationFn: (args: { sourceIri: string; target: AlignmentCandidate }) =>
      alignmentsApi.create({
        sourceSlug,
        sourceIri: args.sourceIri,
        targetSlug,
        targetIri: args.target.iri,
        kind,
        status: "accepted",
        confidence: args.target.score,
        justification: args.target.justification,
      }),
    onSuccess: () => {
      setMessage("Accepted.");
      qc.invalidateQueries({ queryKey: ["alignments", sourceSlug, targetSlug] });
    },
    onError: (e: Error) => setMessage(`Reject failed: ${e.message}`),
  });

  const reject = useMutation({
    mutationFn: (args: { sourceIri: string; target: AlignmentCandidate }) =>
      alignmentsApi.create({
        sourceSlug,
        sourceIri: args.sourceIri,
        targetSlug,
        targetIri: args.target.iri,
        kind,
        status: "rejected",
        confidence: args.target.score,
        justification: args.target.justification,
      }),
    onSuccess: () => {
      setMessage("Rejected.");
      qc.invalidateQueries({ queryKey: ["alignments", sourceSlug, targetSlug] });
    },
    onError: (e: Error) => setMessage(`Reject failed: ${e.message}`),
  });

  const removeAlignment = useMutation({
    mutationFn: (id: string) => alignmentsApi.delete(id),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["alignments", sourceSlug, targetSlug] }),
  });

  const currentRow: SuggestionRow | undefined = suggestions[activeRow];
  const currentCandidate: AlignmentCandidate | undefined =
    currentRow?.candidates[activeCandidate];

  const acceptedIndex = useMemo(() => {
    const map = new Map<string, Alignment>();
    for (const a of existing.data ?? []) {
      map.set(`${a.sourceIri}|${a.targetIri}`, a);
    }
    return map;
  }, [existing.data]);

  const handleAccept = useCallback(() => {
    if (!currentRow || !currentCandidate) return;
    accept.mutate({ sourceIri: currentRow.sourceIri, target: currentCandidate });
  }, [accept, currentRow, currentCandidate]);

  const handleReject = useCallback(() => {
    if (!currentRow || !currentCandidate) return;
    reject.mutate({ sourceIri: currentRow.sourceIri, target: currentCandidate });
  }, [reject, currentRow, currentCandidate]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (!suggestions.length) return;
      const row = suggestions[activeRow];
      const max = (row?.candidates.length ?? 1) - 1;
      if (e.key === "j") setActiveCandidate((i) => Math.min(i + 1, max));
      else if (e.key === "k") setActiveCandidate((i) => Math.max(i - 1, 0));
      else if (e.key === "J")
        setActiveRow((i) => {
          const n = Math.min(i + 1, suggestions.length - 1);
          setActiveCandidate(0);
          return n;
        });
      else if (e.key === "K")
        setActiveRow((i) => {
          const n = Math.max(i - 1, 0);
          setActiveCandidate(0);
          return n;
        });
      else if (e.key === "a") handleAccept();
      else if (e.key === "r") handleReject();
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [suggestions, activeRow, handleAccept, handleReject]);

  return (
    <div className="al-page">
      <style jsx>{`
        .al-page {
          --al-ink: hsl(200 30% 8%);
          --al-surface: hsl(200 24% 11%);
          --al-surface-2: hsl(200 20% 15%);
          --al-border: hsl(200 18% 22%);
          --al-fg: hsl(160 12% 88%);
          --al-muted: hsl(200 10% 58%);
          --al-teal: hsl(175 62% 45%);
          --al-teal-dim: hsl(175 48% 28%);
          --al-amber: hsl(36 88% 62%);
          --al-rust: hsl(8 68% 56%);
          --al-mono: "JetBrains Mono", "Fira Code", "IBM Plex Mono", ui-monospace,
            SFMono-Regular, Menlo, monospace;

          min-height: calc(100vh - 4rem);
          margin-inline: calc(50% - 50vw);
          padding: 2.5rem clamp(1rem, 5vw, 4rem) 4rem;
          color: var(--al-fg);
          background:
            radial-gradient(1200px 500px at 10% -10%, hsl(175 60% 30% / 0.25), transparent 60%),
            radial-gradient(800px 400px at 95% 110%, hsl(36 85% 55% / 0.1), transparent 60%),
            repeating-linear-gradient(
              0deg,
              transparent 0,
              transparent 31px,
              hsl(200 18% 22% / 0.35) 31px,
              hsl(200 18% 22% / 0.35) 32px
            ),
            var(--al-ink);
          font-family: var(--al-mono);
          animation: al-fade 0.6s ease-out;
        }
        @keyframes al-fade {
          from { opacity: 0; transform: translateY(6px); }
          to { opacity: 1; transform: none; }
        }
        .al-header {
          display: flex;
          align-items: baseline;
          gap: 0.75rem;
          margin-bottom: 2rem;
          animation: al-slide 0.5s 0.05s both;
        }
        @keyframes al-slide {
          from { opacity: 0; transform: translateX(-10px); }
          to { opacity: 1; transform: none; }
        }
        .al-title {
          font-size: 2.1rem;
          letter-spacing: -0.02em;
          font-weight: 600;
          color: var(--al-fg);
        }
        .al-title::before {
          content: "∴ ";
          color: var(--al-teal);
        }
        .al-subtitle {
          color: var(--al-muted);
          font-size: 0.82rem;
          letter-spacing: 0.02em;
        }
        .al-controls {
          display: grid;
          grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
          gap: 0.75rem 1rem;
          padding: 1rem 1.25rem;
          border: 1px solid var(--al-border);
          background: linear-gradient(180deg, var(--al-surface), var(--al-ink));
          border-radius: 10px;
          margin-bottom: 1.5rem;
          animation: al-slide 0.5s 0.12s both;
        }
        .al-field {
          display: flex;
          flex-direction: column;
          gap: 0.4rem;
        }
        .al-field label {
          font-size: 0.66rem;
          text-transform: uppercase;
          letter-spacing: 0.16em;
          color: var(--al-muted);
        }
        .al-field select {
          background: var(--al-surface-2);
          color: var(--al-fg);
          border: 1px solid var(--al-border);
          padding: 0.5rem 0.6rem;
          border-radius: 6px;
          font-family: var(--al-mono);
          font-size: 0.8rem;
          appearance: none;
        }
        .al-actions {
          display: flex;
          gap: 0.5rem;
          align-items: end;
        }
        .al-btn {
          font-family: var(--al-mono);
          font-size: 0.75rem;
          letter-spacing: 0.1em;
          text-transform: uppercase;
          padding: 0.55rem 0.9rem;
          border-radius: 6px;
          border: 1px solid var(--al-border);
          background: var(--al-surface-2);
          color: var(--al-fg);
          cursor: pointer;
          transition: transform 120ms ease, border-color 120ms ease;
        }
        .al-btn:hover:not(:disabled) {
          border-color: var(--al-teal);
          transform: translateY(-1px);
        }
        .al-btn:disabled {
          opacity: 0.4;
          cursor: not-allowed;
        }
        .al-btn.accent {
          background: linear-gradient(180deg, var(--al-teal-dim), transparent), var(--al-surface-2);
          border-color: var(--al-teal);
        }
        .al-message {
          color: var(--al-amber);
          font-size: 0.78rem;
          margin-bottom: 1rem;
          padding: 0.5rem 0.75rem;
          border-left: 2px solid var(--al-amber);
          background: hsl(36 85% 50% / 0.06);
        }
        .al-split {
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 1rem;
          animation: al-slide 0.5s 0.2s both;
        }
        @media (max-width: 900px) {
          .al-split { grid-template-columns: 1fr; }
        }
        .al-pane {
          border: 1px solid var(--al-border);
          background: var(--al-surface);
          border-radius: 10px;
          overflow: hidden;
        }
        .al-pane-head {
          padding: 0.8rem 1rem;
          border-bottom: 1px solid var(--al-border);
          display: flex;
          align-items: center;
          gap: 0.5rem;
          font-size: 0.72rem;
          text-transform: uppercase;
          letter-spacing: 0.14em;
          color: var(--al-muted);
        }
        .al-pane-head::before {
          content: "";
          width: 8px;
          height: 8px;
          border-radius: 50%;
          background: var(--pane-color, var(--al-teal));
          box-shadow: 0 0 12px var(--pane-color, var(--al-teal));
        }
        .al-list {
          max-height: 520px;
          overflow-y: auto;
        }
        .al-row {
          display: grid;
          grid-template-columns: 1fr auto;
          gap: 0.5rem 1rem;
          padding: 0.7rem 1rem;
          border-bottom: 1px solid var(--al-border);
          cursor: pointer;
          transition: background 150ms ease;
        }
        .al-row:hover {
          background: hsl(175 60% 40% / 0.05);
        }
        .al-row.active {
          background: linear-gradient(
            90deg,
            hsl(175 60% 45% / 0.12),
            transparent 80%
          );
          border-left: 2px solid var(--al-teal);
        }
        .al-row-label {
          color: var(--al-fg);
          font-size: 0.9rem;
          font-weight: 600;
        }
        .al-row-iri {
          color: var(--al-muted);
          font-size: 0.7rem;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
          max-width: 100%;
        }
        .al-row-score {
          color: var(--al-amber);
          font-size: 0.72rem;
          align-self: center;
        }
        .al-cand {
          padding: 0.8rem 1rem;
          border-bottom: 1px solid var(--al-border);
          display: grid;
          grid-template-columns: 1fr auto;
          gap: 0.4rem 1rem;
          cursor: pointer;
          transition: background 150ms ease;
        }
        .al-cand:hover { background: hsl(36 80% 55% / 0.06); }
        .al-cand.active {
          background: linear-gradient(90deg, hsl(36 85% 55% / 0.1), transparent 80%);
          border-left: 2px solid var(--al-amber);
        }
        .al-cand.accepted {
          border-left: 2px solid var(--al-teal);
        }
        .al-cand.rejected {
          opacity: 0.5;
          border-left: 2px solid var(--al-rust);
        }
        .al-cand-label {
          color: var(--al-fg);
          font-size: 0.88rem;
        }
        .al-cand-iri {
          color: var(--al-muted);
          font-size: 0.68rem;
          grid-column: 1 / -1;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .al-cand-just {
          color: var(--al-muted);
          font-size: 0.75rem;
          grid-column: 1 / -1;
          font-style: italic;
          line-height: 1.5;
        }
        .al-cand-score {
          color: var(--al-teal);
          font-size: 0.8rem;
          align-self: start;
        }
        .al-help {
          margin-top: 1rem;
          padding: 0.7rem 1rem;
          border: 1px dashed var(--al-border);
          border-radius: 8px;
          color: var(--al-muted);
          font-size: 0.72rem;
          display: flex;
          gap: 1.5rem;
          flex-wrap: wrap;
        }
        .al-help kbd {
          font-family: var(--al-mono);
          background: var(--al-surface-2);
          padding: 0.1rem 0.4rem;
          border: 1px solid var(--al-border);
          border-radius: 4px;
          color: var(--al-teal);
        }
        .al-existing {
          margin-top: 1.5rem;
          animation: al-slide 0.5s 0.28s both;
        }
        .al-existing h2 {
          font-size: 0.8rem;
          text-transform: uppercase;
          letter-spacing: 0.16em;
          color: var(--al-muted);
          margin-bottom: 0.6rem;
        }
        .al-existing-row {
          display: grid;
          grid-template-columns: 1.5rem 1fr 1fr auto;
          gap: 0.8rem;
          align-items: center;
          padding: 0.5rem 0.9rem;
          border: 1px solid var(--al-border);
          border-radius: 6px;
          margin-bottom: 0.35rem;
          font-size: 0.75rem;
          background: var(--al-surface);
        }
        .al-existing-row .kind-glyph {
          font-size: 1.1rem;
          text-align: center;
          color: var(--al-teal);
        }
        .al-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          display: inline-block;
          margin-right: 0.4rem;
        }
      `}</style>

      <header className="al-header">
        <h1 className="al-title">alignment canvas</h1>
        <span className="al-subtitle">
          hub ⟵ embedding shortlist ⟵ LLM rerank ⟵ spoke
        </span>
      </header>

      <section className="al-controls">
        <div className="al-field">
          <label>spoke (source)</label>
          <select value={sourceSlug} onChange={(e) => setSourceSlug(e.target.value)}>
            <option value="">—</option>
            {spokes.map((o: OntologySummary) => (
              <option key={o.slug} value={o.slug}>
                {o.label ?? o.slug} · {o.role}
              </option>
            ))}
          </select>
        </div>
        <div className="al-field">
          <label>hub (target)</label>
          <select value={targetSlug} onChange={(e) => setTargetSlug(e.target.value)}>
            <option value="">—</option>
            {hubs.map((o: OntologySummary) => (
              <option key={o.slug} value={o.slug}>
                {o.label ?? o.slug} · hub
              </option>
            ))}
          </select>
        </div>
        <div className="al-field">
          <label>mapping kind</label>
          <select value={kind} onChange={(e) => setKind(e.target.value as Alignment["kind"])}>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {KIND_GLYPH[k]}  {k}
              </option>
            ))}
          </select>
        </div>
        <div className="al-actions">
          <button
            className="al-btn"
            onClick={() => sourceSlug && runEmbed.mutate(sourceSlug)}
            disabled={!sourceSlug || runEmbed.isPending}
          >
            embed spoke
          </button>
          <button
            className="al-btn"
            onClick={() => targetSlug && runEmbed.mutate(targetSlug)}
            disabled={!targetSlug || runEmbed.isPending}
          >
            embed hub
          </button>
          <button
            className="al-btn accent"
            onClick={() => runSuggest.mutate()}
            disabled={!sourceSlug || !targetSlug || runSuggest.isPending}
          >
            {runSuggest.isPending ? "thinking…" : "suggest"}
          </button>
        </div>
      </section>

      {message && <div className="al-message">{message}</div>}

      <div className="al-split">
        <div className="al-pane" style={{ ["--pane-color" as string]: "var(--al-teal)" }}>
          <div className="al-pane-head">
            spoke classes · {suggestions.length}
          </div>
          <div className="al-list">
            {suggestions.length === 0 ? (
              <div style={{ padding: "2rem", color: "var(--al-muted)", fontSize: "0.8rem" }}>
                Run <em>embed spoke</em> + <em>embed hub</em>, then <em>suggest</em>.
              </div>
            ) : (
              suggestions.map((row, i) => (
                <div
                  key={row.sourceIri}
                  className={`al-row ${i === activeRow ? "active" : ""}`}
                  onClick={() => {
                    setActiveRow(i);
                    setActiveCandidate(0);
                  }}
                >
                  <div>
                    <div className="al-row-label">
                      {row.sourceLabel ?? row.sourceIri.split(/[#/]/).pop()}
                    </div>
                    <div className="al-row-iri">{row.sourceIri}</div>
                  </div>
                  <div className="al-row-score">
                    {row.candidates.length} hit
                    {row.candidates.length === 1 ? "" : "s"}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="al-pane" style={{ ["--pane-color" as string]: "var(--al-amber)" }}>
          <div className="al-pane-head">
            hub candidates · {currentRow?.candidates.length ?? 0}
          </div>
          <div className="al-list">
            {!currentRow && (
              <div style={{ padding: "2rem", color: "var(--al-muted)", fontSize: "0.8rem" }}>
                Pick a spoke class on the left.
              </div>
            )}
            {currentRow?.candidates.map((c, i) => {
              const key = `${currentRow.sourceIri}|${c.iri}`;
              const existingAlignment = acceptedIndex.get(key);
              const cls =
                existingAlignment?.status === "accepted"
                  ? "accepted"
                  : existingAlignment?.status === "rejected"
                  ? "rejected"
                  : "";
              return (
                <div
                  key={c.iri}
                  className={`al-cand ${i === activeCandidate ? "active" : ""} ${cls}`}
                  onClick={() => setActiveCandidate(i)}
                >
                  <div>
                    <div className="al-cand-label">
                      {c.label ?? c.iri.split(/[#/]/).pop()}
                    </div>
                    <div className="al-cand-iri">{c.iri}</div>
                  </div>
                  <div className="al-cand-score">{c.score.toFixed(3)}</div>
                  {c.justification && (
                    <div className="al-cand-just">" {c.justification} "</div>
                  )}
                </div>
              );
            })}
          </div>
          {currentRow && currentCandidate && (
            <div
              style={{
                padding: "0.9rem 1rem",
                borderTop: "1px solid var(--al-border)",
                display: "flex",
                gap: "0.5rem",
              }}
            >
              <button className="al-btn accent" onClick={handleAccept} disabled={accept.isPending}>
                accept · a
              </button>
              <button className="al-btn" onClick={handleReject} disabled={reject.isPending}>
                reject · r
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="al-help">
        <span>
          <kbd>j</kbd>/<kbd>k</kbd> candidate
        </span>
        <span>
          <kbd>J</kbd>/<kbd>K</kbd> source class
        </span>
        <span>
          <kbd>a</kbd> accept
        </span>
        <span>
          <kbd>r</kbd> reject
        </span>
      </div>

      {sourceSlug && targetSlug && (existing.data?.length ?? 0) > 0 && (
        <section className="al-existing">
          <h2>asserted · {existing.data!.length}</h2>
          {existing.data!.map((a) => (
            <div key={a.id} className="al-existing-row">
              <span className="kind-glyph">{KIND_GLYPH[a.kind]}</span>
              <span>
                <span className="al-dot" style={{ background: STATUS_COLOR[a.status] }} />
                <code>{a.sourceIri}</code>
              </span>
              <code style={{ color: "var(--al-muted)" }}>{a.targetIri}</code>
              <button
                className="al-btn"
                onClick={() => removeAlignment.mutate(a.id)}
                disabled={removeAlignment.isPending}
              >
                delete
              </button>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
