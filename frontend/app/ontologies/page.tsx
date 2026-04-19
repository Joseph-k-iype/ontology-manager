"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { api, type OntologySummary } from "@/lib/api";

export default function OntologiesPage() {
  const { data, isLoading, error } = useQuery({
    queryKey: ["ontologies"],
    queryFn: api.listOntologies,
  });

  if (isLoading) return <p>Loading…</p>;
  if (error) return <p className="text-destructive">Error: {(error as Error).message}</p>;

  return (
    <div className="flex flex-col gap-6">
      <header className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold tracking-tight">Ontologies</h1>
        <Link
          href="/ontologies/new"
          className="rounded-md border bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground"
        >
          Import ontology
        </Link>
      </header>

      {data && data.length === 0 ? (
        <EmptyState />
      ) : (
        <ul className="divide-y rounded-lg border">
          {data?.map((o: OntologySummary) => (
            <li key={o.slug} className="flex items-center gap-4 p-4">
              <RoleBadge role={o.role} />
              <div className="flex-1">
                <Link
                  href={`/ontologies/${o.slug}/classes`}
                  className="font-medium hover:underline"
                >
                  {o.label ?? o.slug}
                </Link>
                <div className="text-xs text-muted-foreground">{o.iri ?? o.slug}</div>
              </div>
              <Stat label="classes" value={o.stats.classes} />
              <Stat label="props" value={o.stats.object_properties + o.stats.datatype_properties} />
              <Stat label="individuals" value={o.stats.individuals} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function EmptyState() {
  return (
    <div className="rounded-lg border-2 border-dashed p-10 text-center text-muted-foreground">
      No ontologies yet. Run <code className="rounded bg-muted px-1.5 py-0.5">make seed</code> to
      load the bundled hub, or{" "}
      <Link href="/ontologies/new" className="font-medium underline">
        import one
      </Link>
      .
    </div>
  );
}

function RoleBadge({ role }: { role: OntologySummary["role"] }) {
  const styles: Record<typeof role, string> = {
    hub: "bg-hub/10 text-hub ring-hub/30",
    spoke: "bg-spoke/10 text-spoke ring-spoke/30",
    core: "bg-muted text-muted-foreground ring-border",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${styles[role]}`}
    >
      {role}
    </span>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="text-right">
      <div className="text-sm font-medium">{value.toLocaleString()}</div>
      <div className="text-xs text-muted-foreground">{label}</div>
    </div>
  );
}
