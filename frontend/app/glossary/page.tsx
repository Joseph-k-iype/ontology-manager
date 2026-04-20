"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  glossaryApi,
  impactApi,
  type GlossaryStatusValue,
  type GlossaryTerm,
  type ImpactDep,
  type ImpactReport,
} from "@/lib/api";
import { FadeUp, Reveal, Rule } from "@/components/motion";

const STATUS_ORDER: GlossaryStatusValue[] = ["proposed", "approved", "deprecated"];

export default function GlossaryPage() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<GlossaryStatusValue | "all">("all");
  const [kind, setKind] = useState<"class" | "concept" | "all">("all");
  const [ontology, setOntology] = useState("");
  const [impactTarget, setImpactTarget] = useState<GlossaryTerm | null>(null);

  const params = useMemo(
    () => ({
      q: q || undefined,
      status: status === "all" ? undefined : status,
      kind: kind === "all" ? undefined : kind,
      ontology: ontology || undefined,
    }),
    [q, status, kind, ontology],
  );

  const terms = useQuery({
    queryKey: ["glossary", params],
    queryFn: () => glossaryApi.list(params),
  });

  const counts = useMemo(() => {
    const out: Record<GlossaryStatusValue | "total", number> = {
      proposed: 0,
      approved: 0,
      deprecated: 0,
      total: 0,
    };
    for (const t of terms.data ?? []) {
      out[t.status] = (out[t.status] ?? 0) + 1;
      out.total += 1;
    }
    return out;
  }, [terms.data]);

  return (
    <div className="flex flex-col gap-12 pb-16">
      <Reveal className="pt-6">
        <FadeUp>
          <div className="eyebrow mb-6">governance · glossary</div>
        </FadeUp>
        <FadeUp>
          <h1 className="max-w-3xl font-display text-4xl font-light leading-[1.04] tracking-tight text-ink md:text-5xl">
            The shared <em className="italic text-ember">vocabulary</em>
            <br />
            your business agrees on.
          </h1>
        </FadeUp>
        <FadeUp>
          <Rule className="mt-8 w-16 origin-left" />
        </FadeUp>
        <FadeUp>
          <p className="mt-6 max-w-2xl text-pretty text-base leading-relaxed text-ink/70">
            Every class and SKOS concept in the workspace, projected as a
            reviewable term. Stewards approve, deprecate, annotate — the
            ontology stays the source of meaning; this table is the source of
            consensus.
          </p>
        </FadeUp>
      </Reveal>

      <FadeUp className="grid grid-cols-2 gap-px overflow-hidden border border-ink/10 bg-ink/10 md:grid-cols-4">
        <Stat label="total" value={counts.total} />
        <Stat label="proposed" value={counts.proposed} />
        <Stat label="approved" value={counts.approved} accent />
        <Stat label="deprecated" value={counts.deprecated} />
      </FadeUp>

      <FadeUp className="flex flex-wrap items-end gap-4">
        <Labeled label="Search">
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="patient, hypertension, encounter…"
            className="input min-w-[260px]"
          />
        </Labeled>
        <Labeled label="Status">
          <select
            value={status}
            onChange={(e) => setStatus(e.target.value as typeof status)}
            className="input"
          >
            <option value="all">any</option>
            {STATUS_ORDER.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </Labeled>
        <Labeled label="Kind">
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as typeof kind)}
            className="input"
          >
            <option value="all">any</option>
            <option value="class">class</option>
            <option value="concept">concept</option>
          </select>
        </Labeled>
        <Labeled label="Ontology">
          <input
            value={ontology}
            onChange={(e) => setOntology(e.target.value)}
            placeholder="clinical-care"
            className="input"
          />
        </Labeled>
        <a
          href={glossaryApi.exportCsvUrl({
            q: params.q,
            status: params.status,
            ontology: params.ontology,
          })}
          target="_blank"
          rel="noreferrer"
          className="ml-auto border border-ink/20 px-5 py-2 text-sm text-ink transition-colors hover:border-ember hover:text-ember"
        >
          Export CSV →
        </a>
      </FadeUp>

      <FadeUp>
        {terms.isLoading && (
          <p className="font-mono text-sm text-ink/50">Reading the graph…</p>
        )}
        {terms.isError && (
          <p className="border border-ember/30 bg-ember/10 p-4 text-sm text-ember">
            Couldn't reach the glossary service: {(terms.error as Error).message}
          </p>
        )}
        {terms.data && terms.data.length === 0 && (
          <p className="border border-dashed border-ink/15 bg-parchment-deep/30 p-8 text-center text-sm text-ink/50">
            No terms match these filters.
          </p>
        )}
        {terms.data && terms.data.length > 0 && (
          <TermTable terms={terms.data} onImpact={setImpactTarget} />
        )}
      </FadeUp>

      {impactTarget && (
        <ImpactModal
          term={impactTarget}
          onClose={() => setImpactTarget(null)}
        />
      )}
    </div>
  );
}

function Stat({
  label,
  value,
  accent,
}: {
  label: string;
  value: number;
  accent?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1 bg-parchment p-6">
      <span className="eyebrow">{label}</span>
      <span
        className={`stat-value ${accent ? "text-ember" : ""}`}
      >
        {value.toLocaleString()}
      </span>
    </div>
  );
}

function Labeled({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <label className="flex flex-col gap-2">
      <span className="font-mono text-[10px] uppercase tracking-[0.22em] text-ink/50">
        {label}
      </span>
      {children}
    </label>
  );
}

function TermTable({
  terms,
  onImpact,
}: {
  terms: GlossaryTerm[];
  onImpact: (t: GlossaryTerm) => void;
}) {
  const qc = useQueryClient();
  const setStatus = useMutation({
    mutationFn: ({
      iri,
      status,
    }: {
      iri: string;
      status: GlossaryStatusValue;
    }) => glossaryApi.setStatus(iri, status),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["glossary"] }),
  });

  return (
    <div className="overflow-hidden border border-ink/10">
      <table className="w-full text-sm">
        <thead className="border-b border-ink/10 bg-parchment-deep/40">
          <tr className="text-left font-mono text-[10px] uppercase tracking-[0.18em] text-ink/55">
            <th className="px-4 py-3 font-normal">Term</th>
            <th className="px-4 py-3 font-normal">Ontology</th>
            <th className="px-4 py-3 font-normal">Kind</th>
            <th className="px-4 py-3 font-normal">Status</th>
            <th className="px-4 py-3 font-normal">Steward</th>
            <th className="px-4 py-3 font-normal text-right">Actions</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-ink/10">
          {terms.map((t) => (
            <tr
              key={`${t.ontologySlug}:${t.iri}`}
              className="hover:bg-parchment-deep/30"
            >
              <td className="px-4 py-4 align-top">
                <div className="flex flex-col gap-1">
                  <span className="font-display text-base tracking-tight text-ink">
                    {t.label}
                  </span>
                  <span className="font-mono text-[11px] text-ink/55">
                    {t.iri}
                  </span>
                  {t.definition && (
                    <p className="mt-1 max-w-[52ch] text-pretty text-xs leading-relaxed text-ink/60">
                      {t.definition}
                    </p>
                  )}
                  {(t.altLabels?.length ?? 0) > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {t.altLabels.map((a) => (
                        <span
                          key={a}
                          className="border border-ink/10 bg-parchment-deep/40 px-1.5 py-0.5 font-mono text-[10px] text-ink/60"
                        >
                          {a}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              </td>
              <td className="px-4 py-4 align-top font-mono text-[11px] text-ink/60">
                {t.ontologySlug}
              </td>
              <td className="px-4 py-4 align-top font-mono text-[11px] text-ink/60">
                {t.kind}
              </td>
              <td className="px-4 py-4 align-top">
                <StatusBadge status={t.status} />
              </td>
              <td className="px-4 py-4 align-top text-xs text-ink/60">
                {t.steward ?? <span className="text-ink/30">—</span>}
              </td>
              <td className="px-4 py-4 align-top">
                <div className="flex flex-wrap items-center justify-end gap-2 text-xs">
                  {t.status !== "approved" && (
                    <button
                      type="button"
                      onClick={() =>
                        setStatus.mutate({ iri: t.iri, status: "approved" })
                      }
                      disabled={setStatus.isPending}
                      className="border border-ember/40 px-3 py-1 text-ember transition-colors hover:bg-ember hover:text-parchment disabled:opacity-40"
                    >
                      Approve
                    </button>
                  )}
                  {t.status !== "deprecated" && (
                    <button
                      type="button"
                      onClick={() => onImpact(t)}
                      className="border border-ink/20 px-3 py-1 text-ink/70 transition-colors hover:border-ink hover:text-ink"
                    >
                      Deprecate…
                    </button>
                  )}
                  {t.status === "deprecated" && (
                    <button
                      type="button"
                      onClick={() =>
                        setStatus.mutate({ iri: t.iri, status: "proposed" })
                      }
                      disabled={setStatus.isPending}
                      className="border border-ink/20 px-3 py-1 text-ink/70 transition-colors hover:border-ink hover:text-ink disabled:opacity-40"
                    >
                      Re-propose
                    </button>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function StatusBadge({ status }: { status: GlossaryStatusValue }) {
  const palette: Record<GlossaryStatusValue, string> = {
    proposed: "border-ink/20 bg-parchment-deep/40 text-ink/70",
    approved: "border-ember/40 bg-ember/10 text-ember",
    deprecated: "border-ink/30 bg-ink/5 text-ink/50 line-through",
  };
  return (
    <span
      className={`inline-flex items-center border px-2 py-0.5 font-mono text-[10px] uppercase tracking-[0.18em] ${palette[status]}`}
    >
      {status}
    </span>
  );
}

function ImpactModal({
  term,
  onClose,
}: {
  term: GlossaryTerm;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const impact = useQuery<ImpactReport>({
    queryKey: ["impact", term.ontologySlug, term.iri],
    queryFn: () => impactApi.analyzeClass(term.ontologySlug, term.iri, 30),
    enabled: term.kind === "class",
  });

  const confirmMut = useMutation({
    mutationFn: () =>
      glossaryApi.setStatus(term.iri, "deprecated", "deprecated via glossary"),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["glossary"] });
      onClose();
    },
  });

  const total = impact.data?.total ?? 0;
  const counts = impact.data?.counts ?? {};
  const heavy = total >= 5;

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-ink/40 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="relative z-50 max-h-[85vh] w-full max-w-3xl overflow-y-auto border border-ink/15 bg-parchment p-8 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="eyebrow mb-3">change impact</div>
        <h2 className="font-display text-2xl tracking-tight text-ink">
          Deprecate <em className="italic text-ember">{term.label}</em>?
        </h2>
        <p className="mt-2 font-mono text-[11px] text-ink/55">{term.iri}</p>
        <div className="hairline my-6" />

        {term.kind !== "class" && (
          <p className="text-sm text-ink/60">
            Impact analysis currently covers classes; SKOS concepts are
            deprecated without dependency checks.
          </p>
        )}

        {term.kind === "class" && (
          <>
            {impact.isLoading && (
              <p className="font-mono text-sm text-ink/50">
                Walking the dependency graph…
              </p>
            )}
            {impact.isError && (
              <p className="border border-ember/30 bg-ember/10 p-3 text-sm text-ember">
                Couldn't analyse: {(impact.error as Error).message}
              </p>
            )}
            {impact.data && (
              <div className="flex flex-col gap-6">
                <div className="grid grid-cols-3 gap-px border border-ink/10 bg-ink/10 md:grid-cols-6">
                  {Object.entries(counts).map(([k, v]) => (
                    <div
                      key={k}
                      className="flex flex-col gap-1 bg-parchment p-3"
                    >
                      <span className="font-mono text-[10px] uppercase tracking-[0.18em] text-ink/50">
                        {k}
                      </span>
                      <span className="font-display text-lg tabular-nums text-ink">
                        {v}
                      </span>
                    </div>
                  ))}
                </div>

                {(impact.data.warnings ?? []).length > 0 && (
                  <div className="border border-ember/30 bg-ember/10 p-3 text-xs text-ember">
                    {impact.data.warnings.map((w, i) => (
                      <div key={i}>{w}</div>
                    ))}
                  </div>
                )}

                {impact.data.deps.length > 0 && <DepsList deps={impact.data.deps} />}

                <p
                  className={`text-sm leading-relaxed ${
                    heavy ? "text-ember" : "text-ink/70"
                  }`}
                >
                  {heavy
                    ? `This class has ${total} dependent items. Deprecating it will leave them orphaned — review the list above before continuing.`
                    : total === 0
                    ? "No dependents found. Safe to deprecate."
                    : `${total} dependent item${total === 1 ? "" : "s"} detected.`}
                </p>
              </div>
            )}
          </>
        )}

        <div className="mt-8 flex items-center justify-between">
          <button
            type="button"
            onClick={onClose}
            className="text-sm text-ink/60 underline decoration-ink/20 underline-offset-4 hover:text-ink"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => confirmMut.mutate()}
            disabled={confirmMut.isPending}
            className="bg-ink px-6 py-2 text-sm font-medium text-parchment transition-colors hover:bg-ember disabled:opacity-50"
          >
            {confirmMut.isPending ? "Deprecating…" : "Confirm deprecate"}
          </button>
        </div>
      </div>
    </div>
  );
}

function DepsList({ deps }: { deps: ImpactDep[] }) {
  const grouped = useMemo(() => {
    const out: Record<string, ImpactDep[]> = {};
    for (const d of deps) {
      (out[d.kind] ??= []).push(d);
    }
    return out;
  }, [deps]);

  return (
    <div className="flex flex-col gap-4 border border-ink/10 bg-parchment-deep/20 p-4">
      {Object.entries(grouped).map(([kind, items]) => (
        <div key={kind}>
          <div className="mb-2 font-mono text-[10px] uppercase tracking-[0.18em] text-ember">
            {kind.replace(/_/g, " ")}
          </div>
          <ul className="space-y-1">
            {items.slice(0, 10).map((d, i) => (
              <li
                key={`${kind}-${i}-${d.iri}`}
                className="flex items-baseline gap-3 text-xs"
              >
                <span className="font-mono text-ink/50">→</span>
                <span className="text-ink">{d.label ?? d.iri}</span>
                <span className="font-mono text-[10px] text-ink/40">
                  {d.iri}
                </span>
                {d.detail && (
                  <span className="text-ink/50">· {d.detail}</span>
                )}
              </li>
            ))}
            {items.length > 10 && (
              <li className="font-mono text-[10px] text-ink/40">
                … and {items.length - 10} more
              </li>
            )}
          </ul>
        </div>
      ))}
    </div>
  );
}
