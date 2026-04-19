"use client";

import { use, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type VersionDiff, type VersionRecord } from "@/lib/api";

export default function VersionsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const qc = useQueryClient();
  const [label, setLabel] = useState("");
  const [selA, setSelA] = useState<number | null>(null);
  const [selB, setSelB] = useState<number | null>(null);
  const [diff, setDiff] = useState<VersionDiff | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const versions = useQuery({
    queryKey: ["versions", slug],
    queryFn: () => api.listVersions(slug),
  });

  const snap = useMutation({
    mutationFn: (lbl: string) => api.snapshot(slug, lbl),
    onSuccess: () => {
      setLabel("");
      setFeedback("Snapshot taken.");
      qc.invalidateQueries({ queryKey: ["versions", slug] });
    },
    onError: (e: Error) => setFeedback(`Snapshot failed: ${e.message}`),
  });

  const del = useMutation({
    mutationFn: (id: number) => api.deleteVersion(slug, id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["versions", slug] });
      setSelA((v) => (v == null ? v : null));
      setSelB((v) => (v == null ? v : null));
      setDiff(null);
    },
    onError: (e: Error) => setFeedback(`Delete failed: ${e.message}`),
  });

  const runDiff = useMutation({
    mutationFn: async (): Promise<VersionDiff> => {
      if (selA == null || selB == null) throw new Error("Pick two versions");
      return api.diffVersions(slug, selA, selB);
    },
    onSuccess: (r) => {
      setDiff(r);
      setFeedback(null);
    },
    onError: (e: Error) => setFeedback(`Diff failed: ${e.message}`),
  });

  const runDiffCurrent = useMutation({
    mutationFn: async (): Promise<VersionDiff> => {
      if (selA == null) throw new Error("Pick a version");
      return api.diffVersionAgainstCurrent(slug, selA);
    },
    onSuccess: (r) => {
      setDiff(r);
      setFeedback(null);
    },
    onError: (e: Error) => setFeedback(`Diff failed: ${e.message}`),
  });

  const rows = useMemo(() => versions.data ?? [], [versions.data]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">
          Versions · <span className="text-muted-foreground">{slug}</span>
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          TTL snapshots of the asserted graph. Inferred edges are excluded,
          so running the reasoner doesn't dirty your diff.
        </p>
      </div>

      <section className="flex flex-wrap items-end gap-2 rounded-lg border p-4">
        <label className="flex flex-1 flex-col gap-1 text-sm">
          <span className="text-muted-foreground">Snapshot label</span>
          <input
            className="rounded-md border bg-background px-2 py-1.5"
            placeholder="pre-migration-v1"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
        </label>
        <button
          className="rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground disabled:opacity-50"
          onClick={() => snap.mutate(label.trim())}
          disabled={!label.trim() || snap.isPending}
        >
          Take snapshot
        </button>
      </section>

      <section className="rounded-lg border">
        <header className="flex items-center justify-between border-b px-4 py-2">
          <h2 className="text-sm font-medium">Snapshots</h2>
          <span className="text-xs text-muted-foreground">{rows.length}</span>
        </header>
        {versions.isLoading ? (
          <p className="p-4 text-sm text-muted-foreground">Loading…</p>
        ) : rows.length === 0 ? (
          <p className="p-4 text-sm text-muted-foreground">
            No snapshots yet.
          </p>
        ) : (
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-muted-foreground">
              <tr>
                <th className="px-3 py-2">A</th>
                <th className="px-3 py-2">B</th>
                <th className="px-3 py-2">Label</th>
                <th className="px-3 py-2">Triples</th>
                <th className="px-3 py-2">Created</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {rows.map((v: VersionRecord) => (
                <tr key={v.id} className="border-t">
                  <td className="px-3 py-2">
                    <input
                      type="radio"
                      name="selA"
                      checked={selA === v.id}
                      onChange={() => setSelA(v.id)}
                    />
                  </td>
                  <td className="px-3 py-2">
                    <input
                      type="radio"
                      name="selB"
                      checked={selB === v.id}
                      onChange={() => setSelB(v.id)}
                    />
                  </td>
                  <td className="px-3 py-2 font-mono">{v.label}</td>
                  <td className="px-3 py-2 text-muted-foreground">
                    {v.triples.toLocaleString()}
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">
                    {v.createdAt}
                  </td>
                  <td className="px-3 py-2 text-right">
                    <button
                      className="text-xs text-destructive hover:underline"
                      onClick={() => del.mutate(v.id)}
                      disabled={del.isPending}
                    >
                      delete
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <div className="flex flex-wrap gap-2">
        <button
          className="rounded-md border px-3 py-2 text-sm disabled:opacity-50"
          onClick={() => runDiff.mutate()}
          disabled={selA == null || selB == null || runDiff.isPending}
        >
          Diff A → B
        </button>
        <button
          className="rounded-md border px-3 py-2 text-sm disabled:opacity-50"
          onClick={() => runDiffCurrent.mutate()}
          disabled={selA == null || runDiffCurrent.isPending}
        >
          Diff A → current
        </button>
      </div>

      {feedback && <p className="text-sm text-muted-foreground">{feedback}</p>}

      {diff && <DiffView diff={diff} />}
    </div>
  );
}

function DiffView({ diff }: { diff: VersionDiff }) {
  return (
    <section className="grid gap-4 md:grid-cols-2">
      <Panel
        title={`Added (${diff.added.length})`}
        tone="added"
        lines={diff.added}
      />
      <Panel
        title={`Removed (${diff.removed.length})`}
        tone="removed"
        lines={diff.removed}
      />
      <p className="md:col-span-2 text-xs text-muted-foreground">
        {diff.unchangedCount.toLocaleString()} triples unchanged.
      </p>
    </section>
  );
}

function Panel({
  title,
  tone,
  lines,
}: {
  title: string;
  tone: "added" | "removed";
  lines: string[];
}) {
  const color =
    tone === "added"
      ? "bg-green-500/10 text-green-900 dark:text-green-300"
      : "bg-destructive/10 text-destructive";
  return (
    <div className="rounded-lg border">
      <h3 className="border-b px-3 py-2 text-sm font-medium">{title}</h3>
      <pre
        className={`${color} max-h-[400px] overflow-auto p-3 font-mono text-[11px] leading-relaxed`}
      >
        {lines.length === 0 ? "(nothing)" : lines.join("\n")}
      </pre>
    </div>
  );
}
