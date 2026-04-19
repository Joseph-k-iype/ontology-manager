"use client";

import type { Route } from "next";
import Link from "next/link";
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import { alignmentsApi, api } from "@/lib/api";
import { FadeUp, Reveal, Rule } from "@/components/motion";

export default function HomePage() {
  const ontologies = useQuery({
    queryKey: ["ontologies"],
    queryFn: api.listOntologies,
  });
  const alignments = useQuery({
    queryKey: ["alignments", "all"],
    queryFn: () => alignmentsApi.list(),
  });
  const recent = useQuery({
    queryKey: ["recent-activities"],
    queryFn: () => api.listRecentActivities(25),
    refetchInterval: 15_000,
  });

  const counts = useMemo(() => {
    const data = ontologies.data ?? [];
    return {
      total: data.length,
      hubs: data.filter((o) => o.role === "hub").length,
      spokes: data.filter((o) => o.role === "spoke").length,
      classes: data.reduce((s, o) => s + (o.stats?.classes ?? 0), 0),
      individuals: data.reduce((s, o) => s + (o.stats?.individuals ?? 0), 0),
    };
  }, [ontologies.data]);

  const alignmentCounts = useMemo(() => {
    const rows = alignments.data ?? [];
    return {
      total: rows.length,
      accepted: rows.filter((r) => r.status === "accepted").length,
      rejected: rows.filter((r) => r.status === "rejected").length,
      suggested: rows.filter((r) => r.status === "suggested").length,
    };
  }, [alignments.data]);

  return (
    <div className="flex flex-col gap-24 pb-16">
      {/* Hero */}
      <Reveal className="pt-12 md:pt-20">
        <FadeUp>
          <div className="eyebrow mb-6">An enterprise ontology manager</div>
        </FadeUp>
        <FadeUp>
          <h1 className="max-w-3xl text-balance font-display text-5xl font-light leading-[1.04] tracking-tight text-ink md:text-7xl">
            The semantic layer,{" "}
            <em className="italic text-ember">curated by hand,</em> computed by
            everything else.
          </h1>
        </FadeUp>
        <FadeUp>
          <Rule className="mt-10 w-16 origin-left" />
        </FadeUp>
        <FadeUp>
          <p className="mt-6 max-w-xl text-pretty text-lg leading-relaxed text-ink/70">
            A hub-and-spoke graph of upper ontologies and your domain
            vocabularies, governed by RDF, OWL and SKOS. Authored in the
            browser, stored in FalkorDB, reasoned with OWL-RL, aligned with
            language models you trust, and auditable to the triple.
          </p>
        </FadeUp>
        <FadeUp>
          <div className="mt-10 flex flex-wrap items-center gap-4">
            <Link
              href="/ontologies"
              className="group relative inline-flex items-center gap-3 bg-ink px-7 py-3 text-sm font-medium text-parchment transition-all hover:bg-ember"
            >
              Open the studio
              <span aria-hidden className="transition-transform group-hover:translate-x-1">
                →
              </span>
            </Link>
            <Link
              href="/alignments"
              className="text-sm text-ink/70 underline decoration-ember decoration-1 underline-offset-4 transition-colors hover:text-ember"
            >
              See the alignment canvas
            </Link>
          </div>
        </FadeUp>
      </Reveal>

      {/* Stats */}
      <Reveal>
        <div className="mb-6 flex items-baseline justify-between">
          <FadeUp>
            <h2 className="font-display text-2xl font-normal tracking-tight text-ink">
              Today, in the graph
            </h2>
          </FadeUp>
          <FadeUp>
            <span className="eyebrow">Snapshot · live</span>
          </FadeUp>
        </div>
        <div className="hairline mb-8" />
        <div className="grid grid-cols-2 gap-10 md:grid-cols-5">
          <Stat
            label="Ontologies"
            value={counts.total}
            sub={`${counts.hubs} hub · ${counts.spokes} spoke`}
          />
          <Stat label="Classes" value={counts.classes} />
          <Stat label="Individuals" value={counts.individuals} />
          <Stat
            label="Alignments"
            value={alignmentCounts.total}
            sub={`${alignmentCounts.accepted} accepted · ${alignmentCounts.suggested} pending`}
          />
          <Stat
            label="Activities observed"
            value={recent.data?.length ?? 0}
            sub="last 25 · refreshes every 15s"
          />
        </div>
      </Reveal>

      {/* Nav cards */}
      <Reveal>
        <FadeUp>
          <h2 className="font-display text-2xl font-normal tracking-tight text-ink">
            Where to go next
          </h2>
        </FadeUp>
        <div className="hairline my-8" />
        <div className="grid grid-cols-1 gap-px overflow-hidden border border-ink/10 bg-ink/10 md:grid-cols-3">
          <NavCard
            href="/ontologies"
            kicker="Architect"
            title="Ontologies"
            desc="Import a spoke, browse the class tree, edit properties. Export as Turtle; round-trips isomorphic."
          />
          <NavCard
            href="/alignments"
            kicker="Architect"
            title="Alignments"
            desc="Embedding shortlist, LangGraph rerank, drag-to-connect. The LLM cannot add candidates it did not see."
          />
          <NavCard
            href="/query"
            kicker="Developer"
            title="Query workbench"
            desc="Natural language to Cypher. Every query read-only, AST-validated, LIMIT injected, 5-second timeout."
          />
        </div>
      </Reveal>

      {/* Activity log */}
      <Reveal>
        <div className="mb-6 flex items-baseline justify-between">
          <FadeUp>
            <h2 className="font-display text-2xl font-normal tracking-tight text-ink">
              Recent activity
            </h2>
          </FadeUp>
          <FadeUp>
            <span className="eyebrow">PROV-O · prov graph</span>
          </FadeUp>
        </div>
        <div className="hairline mb-8" />
        {recent.isLoading && (
          <FadeUp>
            <p className="font-mono text-sm text-ink/50">Reading the graph…</p>
          </FadeUp>
        )}
        {recent.data && recent.data.length === 0 && (
          <FadeUp>
            <div className="border border-dashed border-ink/15 bg-parchment/40 p-12 text-center text-sm text-ink/50">
              The ledger is empty. Import an ontology to begin.
            </div>
          </FadeUp>
        )}
        {recent.data && recent.data.length > 0 && (
          <FadeUp>
            <ul className="divide-y divide-ink/10 border-y border-ink/10">
              {recent.data.slice(0, 10).map((a) => (
                <li
                  key={a.iri}
                  className="grid grid-cols-[10rem_12rem_1fr_auto] items-center gap-6 px-1 py-4 text-sm transition-colors hover:bg-parchment-deep/40"
                >
                  <span className="font-mono text-xs text-ink/50">
                    {new Date(a.endedAt).toLocaleString()}
                  </span>
                  <span className="font-mono text-xs uppercase tracking-[0.14em] text-ember">
                    {a.type}
                  </span>
                  <span className="truncate font-mono text-xs text-ink/60">
                    {a.targetIri ?? a.targetSlug ?? "—"}
                  </span>
                  <span className="font-display text-sm italic text-ink/80">
                    {a.actor}
                  </span>
                </li>
              ))}
            </ul>
          </FadeUp>
        )}
      </Reveal>

      {/* Manifesto block */}
      <Reveal>
        <div className="grid grid-cols-1 gap-12 md:grid-cols-[1fr_2fr]">
          <FadeUp>
            <div className="eyebrow">Principles</div>
            <Rule className="mt-4 w-10 origin-left" />
          </FadeUp>
          <FadeUp>
            <ol className="space-y-8">
              <Principle
                n="01"
                title="The ontology is the interface."
                body="Models change, vendors change, dashboards change. The shared meaning underneath is the only thing worth investing in."
              />
              <Principle
                n="02"
                title="Reason ahead. Read fast."
                body="Inference is materialized on write, tagged, and auditable. Queries never wait on the reasoner."
              />
              <Principle
                n="03"
                title="The LLM is the draft, not the ruling."
                body="Every model output passes through a deterministic tool — AST check, SHACL dry-run, shortlist membership — before it becomes fact."
              />
              <Principle
                n="04"
                title="Nothing is untraceable."
                body="Every mutation writes a PROV-O activity. The `prov` graph has no write endpoint. Audit is the floor, not the ceiling."
              />
            </ol>
          </FadeUp>
        </div>
      </Reveal>
    </div>
  );
}

function Stat({
  label,
  value,
  sub,
}: {
  label: string;
  value: number;
  sub?: string;
}) {
  return (
    <FadeUp className="flex flex-col gap-1">
      <div className="eyebrow">{label}</div>
      <div className="stat-value">{value.toLocaleString()}</div>
      {sub && (
        <div className="font-mono text-[11px] text-ink/50">{sub}</div>
      )}
    </FadeUp>
  );
}

function NavCard({
  href,
  kicker,
  title,
  desc,
}: {
  href: Route;
  kicker: string;
  title: string;
  desc: string;
}) {
  return (
    <Link
      href={href}
      className="group relative flex flex-col gap-3 bg-parchment p-8 transition-colors hover:bg-parchment-deep/60"
    >
      <span className="eyebrow">{kicker}</span>
      <div className="font-display text-2xl font-normal tracking-tight text-ink">
        {title}
      </div>
      <p className="max-w-md text-sm leading-relaxed text-ink/60">{desc}</p>
      <span className="mt-2 inline-flex items-center gap-2 text-sm text-ember transition-transform group-hover:translate-x-1">
        Open
        <span aria-hidden>→</span>
      </span>
    </Link>
  );
}

function Principle({
  n,
  title,
  body,
}: {
  n: string;
  title: string;
  body: string;
}) {
  return (
    <li className="grid grid-cols-[3rem_1fr] gap-6">
      <span className="font-mono text-xs text-ember">{n}</span>
      <div>
        <div className="font-display text-xl italic text-ink">{title}</div>
        <p className="mt-2 text-sm leading-relaxed text-ink/60">{body}</p>
      </div>
    </li>
  );
}
