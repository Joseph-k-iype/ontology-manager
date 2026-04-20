"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import {
  dashboardApi,
  type ActivityRecord,
  type DashboardSummary,
  type ProjectSnapshot,
} from "@/lib/api";
import { FadeUp, Reveal, Rule } from "@/components/motion";

export default function ExecPage() {
  const summary = useQuery<DashboardSummary>({
    queryKey: ["exec-summary"],
    queryFn: () => dashboardApi.summary(50),
    refetchInterval: 30_000,
  });

  if (summary.isLoading) {
    return (
      <div className="pt-12 font-mono text-sm text-ink/50">
        Reading the whole workspace…
      </div>
    );
  }

  if (summary.isError) {
    return (
      <div className="pt-12">
        <p className="border border-ember/30 bg-ember/10 p-4 text-sm text-ember">
          Couldn't reach the dashboard service:{" "}
          {(summary.error as Error).message}
        </p>
      </div>
    );
  }

  const data = summary.data!;
  const hubCount = data.ontologies.hub ?? 0;
  const spokeCount = data.ontologies.spoke ?? 0;
  const refCount = data.ontologies.reference ?? 0;
  const coreCount = data.ontologies.core ?? 0;
  const totalOnto = hubCount + spokeCount + refCount + coreCount;

  const alignAccepted = data.alignments.accepted ?? 0;
  const alignProposed = data.alignments.proposed ?? 0;
  const alignRejected = data.alignments.rejected ?? 0;
  const alignTotal = alignAccepted + alignProposed + alignRejected;

  const glossApproved = data.glossary.approved ?? 0;
  const glossProposed = data.glossary.proposed ?? 0;
  const glossDeprecated = data.glossary.deprecated ?? 0;

  const ingestSuccess = data.ingest.success ?? 0;
  const ingestFailed = data.ingest.failed ?? 0;
  const ingestRunning = data.ingest.running ?? 0;
  const ingestTotal = ingestSuccess + ingestFailed + ingestRunning;

  return (
    <div className="flex flex-col gap-16 pb-16">
      <Reveal className="pt-6">
        <FadeUp>
          <div className="eyebrow mb-6">executive · dashboard</div>
        </FadeUp>
        <FadeUp>
          <h1 className="max-w-3xl font-display text-4xl font-light leading-[1.04] tracking-tight text-ink md:text-6xl">
            How the <em className="italic text-ember">semantic layer</em> is
            doing.
          </h1>
        </FadeUp>
        <FadeUp>
          <Rule className="mt-10 w-16 origin-left" />
        </FadeUp>
        <FadeUp>
          <p className="mt-6 max-w-2xl text-pretty text-base leading-relaxed text-ink/70">
            One screen per question a sponsor would ask. Numbers refresh every
            thirty seconds — no caching, the graph is the source.
          </p>
        </FadeUp>
      </Reveal>

      <FadeUp className="grid grid-cols-2 gap-px overflow-hidden border border-ink/10 bg-ink/10 lg:grid-cols-4">
        <Kpi
          label="projects"
          value={data.projects}
          hint="business initiatives"
        />
        <Kpi
          label="ontologies"
          value={totalOnto}
          hint={`${hubCount} hub · ${spokeCount} spoke · ${refCount} ref`}
        />
        <Kpi
          label="classes"
          value={data.classes}
          hint={`${data.individuals.toLocaleString()} individuals`}
        />
        <Kpi
          label="bindings"
          value={data.bindings}
          hint="physical tables mapped"
          accent
        />
      </FadeUp>

      <FadeUp>
        <SectionHeader
          title="Alignment"
          eyebrow="hub ↔ spoke"
          hint="how much of the graph has crossed the bridge"
        />
        <div className="mt-6 grid grid-cols-1 gap-6 md:grid-cols-3">
          <Funnel
            label="proposed"
            value={alignProposed}
            total={alignTotal}
          />
          <Funnel
            label="accepted"
            value={alignAccepted}
            total={alignTotal}
            accent
          />
          <Funnel
            label="rejected"
            value={alignRejected}
            total={alignTotal}
            muted
          />
        </div>
      </FadeUp>

      <FadeUp>
        <SectionHeader
          title="Glossary"
          eyebrow="shared vocabulary"
          hint="consensus across the business"
        />
        <div className="mt-6 grid grid-cols-1 gap-6 md:grid-cols-3">
          <Funnel
            label="proposed"
            value={glossProposed}
            total={glossProposed + glossApproved + glossDeprecated}
          />
          <Funnel
            label="approved"
            value={glossApproved}
            total={glossProposed + glossApproved + glossDeprecated}
            accent
          />
          <Funnel
            label="deprecated"
            value={glossDeprecated}
            total={glossProposed + glossApproved + glossDeprecated}
            muted
          />
        </div>
      </FadeUp>

      <FadeUp>
        <SectionHeader
          title="Ingestion"
          eyebrow="physical data"
          hint="is real data flowing?"
        />
        <div className="mt-6 grid grid-cols-1 gap-6 md:grid-cols-3">
          <Funnel label="success" value={ingestSuccess} total={ingestTotal} accent />
          <Funnel label="failed" value={ingestFailed} total={ingestTotal} warn />
          <Funnel label="running" value={ingestRunning} total={ingestTotal} muted />
        </div>
      </FadeUp>

      <FadeUp>
        <SectionHeader
          title="Projects"
          eyebrow="per-initiative health"
          hint="what each team is running"
        />
        <div className="mt-6">
          <ProjectHealth projects={data.perProject} />
        </div>
      </FadeUp>

      <FadeUp>
        <SectionHeader
          title="Activity"
          eyebrow="governance trail"
          hint="recent PROV-O events"
        />
        <div className="mt-6">
          <ActivityFeed activities={data.recentActivities} />
        </div>
      </FadeUp>
    </div>
  );
}

function Kpi({
  label,
  value,
  hint,
  accent,
}: {
  label: string;
  value: number;
  hint?: string;
  accent?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1 bg-parchment p-6">
      <span className="eyebrow">{label}</span>
      <span className={`stat-value ${accent ? "text-ember" : ""}`}>
        {value.toLocaleString()}
      </span>
      {hint && (
        <span className="mt-1 font-mono text-[10px] uppercase tracking-[0.18em] text-ink/40">
          {hint}
        </span>
      )}
    </div>
  );
}

function SectionHeader({
  title,
  eyebrow,
  hint,
}: {
  title: string;
  eyebrow: string;
  hint: string;
}) {
  return (
    <div className="flex flex-col gap-2">
      <span className="eyebrow">{eyebrow}</span>
      <h2 className="font-display text-2xl tracking-tight text-ink">{title}</h2>
      <p className="max-w-xl text-sm text-ink/60">{hint}</p>
      <div className="hairline mt-4" />
    </div>
  );
}

function Funnel({
  label,
  value,
  total,
  accent,
  muted,
  warn,
}: {
  label: string;
  value: number;
  total: number;
  accent?: boolean;
  muted?: boolean;
  warn?: boolean;
}) {
  const pct = total > 0 ? Math.round((value / total) * 100) : 0;
  const color = accent
    ? "bg-ember"
    : warn
    ? "bg-ink/80"
    : muted
    ? "bg-ink/30"
    : "bg-ink/55";
  return (
    <div className="flex flex-col gap-3 border border-ink/10 bg-parchment/60 p-5">
      <div className="flex items-baseline justify-between">
        <span className="eyebrow">{label}</span>
        <span className="font-mono text-[10px] text-ink/40">{pct}%</span>
      </div>
      <span className={`stat-value ${accent ? "text-ember" : ""}`}>
        {value.toLocaleString()}
      </span>
      <div className="h-1 overflow-hidden bg-ink/5">
        <div
          className={`h-full transition-all ${color}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

function ProjectHealth({ projects }: { projects: ProjectSnapshot[] }) {
  if (projects.length === 0) {
    return (
      <p className="border border-dashed border-ink/15 bg-parchment-deep/30 p-8 text-center text-sm text-ink/50">
        No projects yet. Start the wizard at{" "}
        <span className="font-mono text-ember">/setup</span>.
      </p>
    );
  }
  return (
    <div className="overflow-hidden border border-ink/10">
      <table className="w-full text-sm">
        <thead className="border-b border-ink/10 bg-parchment-deep/40">
          <tr className="text-left font-mono text-[10px] uppercase tracking-[0.18em] text-ink/55">
            <th className="px-4 py-3 font-normal">Project</th>
            <th className="px-4 py-3 font-normal">Ontologies</th>
            <th className="px-4 py-3 font-normal text-right">Bindings</th>
            <th className="px-4 py-3 font-normal text-right">Ingests</th>
            <th className="px-4 py-3 font-normal">Last run</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-ink/10">
          {projects.map((p) => {
            const healthy = p.healthyIngests;
            const failed = p.failedIngests;
            const total = healthy + failed;
            const healthyPct =
              total > 0 ? Math.round((healthy / total) * 100) : null;
            return (
              <tr key={p.projectId} className="hover:bg-parchment-deep/30">
                <td className="px-4 py-4 align-top">
                  <div className="flex flex-col gap-1">
                    <span className="font-display text-base tracking-tight text-ink">
                      {p.name}
                    </span>
                    <span className="font-mono text-[11px] text-ink/55">
                      {p.slug}
                    </span>
                  </div>
                </td>
                <td className="px-4 py-4 align-top">
                  {p.ontologies.length === 0 ? (
                    <span className="text-ink/40">—</span>
                  ) : (
                    <div className="flex flex-wrap gap-1">
                      {p.ontologies.map((o) => (
                        <span
                          key={o}
                          className="border border-ink/10 bg-parchment-deep/40 px-1.5 py-0.5 font-mono text-[10px] text-ink/65"
                        >
                          {o}
                        </span>
                      ))}
                    </div>
                  )}
                </td>
                <td className="px-4 py-4 align-top text-right font-mono text-sm tabular-nums text-ink">
                  {p.bindings}
                </td>
                <td className="px-4 py-4 align-top text-right">
                  {total === 0 ? (
                    <span className="font-mono text-xs text-ink/40">
                      none yet
                    </span>
                  ) : (
                    <span
                      className={`font-mono text-xs ${
                        failed === 0
                          ? "text-ember"
                          : healthy === 0
                          ? "text-ink"
                          : "text-ink/70"
                      }`}
                    >
                      {healthy}/{total}
                      {healthyPct !== null && ` · ${healthyPct}%`}
                    </span>
                  )}
                </td>
                <td className="px-4 py-4 align-top font-mono text-xs text-ink/55">
                  {p.lastIngest ? formatWhen(p.lastIngest) : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ActivityFeed({ activities }: { activities: ActivityRecord[] }) {
  const rows = useMemo(() => activities.slice(0, 25), [activities]);
  if (rows.length === 0) {
    return (
      <p className="border border-dashed border-ink/15 bg-parchment-deep/30 p-8 text-center text-sm text-ink/50">
        No activity recorded yet.
      </p>
    );
  }
  return (
    <ul className="divide-y divide-ink/10 border-y border-ink/10">
      {rows.map((a) => (
        <li
          key={a.iri}
          className="grid grid-cols-[120px_1fr_auto] items-baseline gap-4 px-1 py-3 text-sm"
        >
          <span className="font-mono text-[11px] text-ember">{a.type}</span>
          <span className="truncate text-ink/80">
            {a.targetSlug && (
              <span className="font-mono text-[11px] text-ink/50">
                {a.targetSlug}
                {" · "}
              </span>
            )}
            {a.targetIri ?? a.iri}
          </span>
          <span className="whitespace-nowrap font-mono text-[11px] text-ink/50">
            {a.actor} · {formatWhen(a.startedAt)}
          </span>
        </li>
      ))}
    </ul>
  );
}

function formatWhen(iso: string): string {
  try {
    const d = new Date(iso);
    const now = new Date();
    const diffMs = now.getTime() - d.getTime();
    const mins = Math.floor(diffMs / 60_000);
    if (mins < 1) return "just now";
    if (mins < 60) return `${mins}m ago`;
    const hours = Math.floor(mins / 60);
    if (hours < 24) return `${hours}h ago`;
    const days = Math.floor(hours / 24);
    if (days < 30) return `${days}d ago`;
    return d.toISOString().slice(0, 10);
  } catch {
    return iso;
  }
}
