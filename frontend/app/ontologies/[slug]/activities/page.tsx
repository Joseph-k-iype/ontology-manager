"use client";

import { use } from "react";
import { useQuery } from "@tanstack/react-query";

import { api, type ActivityRecord } from "@/lib/api";

const TYPE_COLORS: Record<string, string> = {
  "ontology.create": "text-emerald-600",
  "ontology.delete": "text-rose-600",
  "ontology.upsertClass": "text-sky-600",
  "ontology.deleteClass": "text-rose-600",
  "reasoner.materialize": "text-amber-600",
  "alignment.accepted": "text-emerald-600",
  "alignment.rejected": "text-rose-600",
  "alignment.suggested": "text-sky-600",
  "alignment.delete": "text-rose-600",
};

export default function ActivitiesPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const q = useQuery({
    queryKey: ["activities", slug],
    queryFn: () => api.listActivities(slug, 200),
    refetchInterval: 10_000,
  });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Activity audit</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Every mutation emits a PROV-O <code>:Activity</code>. Polls every 10s.
        </p>
      </div>

      {q.isLoading && (
        <p className="text-sm text-muted-foreground">Loading…</p>
      )}
      {q.error && (
        <p className="text-sm text-destructive">
          Failed to load: {(q.error as Error).message}
        </p>
      )}

      {q.data && q.data.length === 0 && (
        <div className="rounded-lg border-2 border-dashed p-10 text-center text-sm text-muted-foreground">
          No recorded activity for this ontology yet.
        </div>
      )}

      {q.data && q.data.length > 0 && (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-left text-sm">
            <thead className="bg-muted text-xs uppercase tracking-wider text-muted-foreground">
              <tr>
                <th className="px-4 py-2">When</th>
                <th className="px-4 py-2">Actor</th>
                <th className="px-4 py-2">Type</th>
                <th className="px-4 py-2">Target</th>
                <th className="px-4 py-2">Payload</th>
              </tr>
            </thead>
            <tbody>
              {q.data.map((a: ActivityRecord) => (
                <tr key={a.iri} className="border-t align-top">
                  <td className="px-4 py-2 font-mono text-xs text-muted-foreground">
                    {new Date(a.endedAt).toLocaleString()}
                  </td>
                  <td className="px-4 py-2 text-xs">
                    <span className="font-medium">{a.actor}</span>
                    {a.role && (
                      <span className="ml-1 text-muted-foreground">
                        ({a.role})
                      </span>
                    )}
                  </td>
                  <td
                    className={`px-4 py-2 font-mono text-xs ${
                      TYPE_COLORS[a.type] ?? "text-foreground"
                    }`}
                  >
                    {a.type}
                  </td>
                  <td className="px-4 py-2 font-mono text-xs text-muted-foreground">
                    {a.targetIri ?? a.targetSlug ?? "—"}
                  </td>
                  <td className="px-4 py-2 font-mono text-xs text-muted-foreground">
                    {Object.keys(a.payload).length === 0
                      ? "—"
                      : JSON.stringify(a.payload)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
