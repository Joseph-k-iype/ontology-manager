"use client";

import { useMemo, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import {
  api,
  queryApi,
  type CypherQueryResult,
  type NLQueryResult,
  type OntologySummary,
} from "@/lib/api";

export default function QueryPage() {
  const ontologies = useQuery({
    queryKey: ["ontologies"],
    queryFn: api.listOntologies,
  });
  const [slug, setSlug] = useState<string>("");
  const [prompt, setPrompt] = useState("");
  const [cypher, setCypher] = useState("");
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [message, setMessage] = useState<string | null>(null);

  const runNL = useMutation({
    mutationFn: (): Promise<NLQueryResult> => queryApi.runNL(slug, prompt),
    onSuccess: (r) => {
      setCypher(r.cypher ?? "");
      setRows(r.rows);
      setMessage(
        r.error ? `Error: ${r.error}` : `${r.explanation} (attempts=${r.attempts})`,
      );
    },
    onError: (e: Error) => setMessage(`Request failed: ${e.message}`),
  });

  const runCypher = useMutation({
    mutationFn: (): Promise<CypherQueryResult> =>
      queryApi.runCypher(slug, cypher),
    onSuccess: (r) => {
      setRows(r.rows);
      const notes = r.notes.length ? ` (${r.notes.join("; ")})` : "";
      setMessage(`Returned ${r.rowCount} row(s)${notes}`);
    },
    onError: (e: Error) => setMessage(`Rejected: ${e.message}`),
  });

  const columns = useMemo(() => {
    const s = new Set<string>();
    for (const r of rows) for (const k of Object.keys(r)) s.add(k);
    return Array.from(s);
  }, [rows]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Query workbench</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Ask in natural language, or edit the generated Cypher and re-run. All
          queries are read-only; LIMIT is injected automatically.
        </p>
      </div>

      <label className="flex flex-col gap-1 text-sm">
        <span className="text-muted-foreground">Ontology</span>
        <select
          className="w-[360px] rounded-md border bg-background px-2 py-1.5"
          value={slug}
          onChange={(e) => setSlug(e.target.value)}
        >
          <option value="">Select…</option>
          {(ontologies.data ?? []).map((o: OntologySummary) => (
            <option key={o.slug} value={o.slug}>
              {o.label ?? o.slug} ({o.role})
            </option>
          ))}
        </select>
      </label>

      <section className="space-y-2">
        <label className="text-sm text-muted-foreground">Natural language</label>
        <textarea
          className="h-[80px] w-full rounded-md border bg-background p-3 text-sm"
          placeholder="Show all classes and their parents"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
        />
        <button
          className="rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground disabled:opacity-50"
          onClick={() => runNL.mutate()}
          disabled={!slug || !prompt.trim() || runNL.isPending}
        >
          {runNL.isPending ? "Thinking…" : "Ask"}
        </button>
      </section>

      <section className="space-y-2">
        <label className="text-sm text-muted-foreground">Cypher</label>
        <textarea
          className="h-[160px] w-full rounded-md border bg-background p-3 font-mono text-xs"
          placeholder="MATCH (c:Class) RETURN c.iri LIMIT 50"
          value={cypher}
          onChange={(e) => setCypher(e.target.value)}
          spellCheck={false}
        />
        <button
          className="rounded-md border px-3 py-2 text-sm disabled:opacity-50"
          onClick={() => runCypher.mutate()}
          disabled={!slug || !cypher.trim() || runCypher.isPending}
        >
          Run Cypher
        </button>
      </section>

      {message && <p className="text-sm text-muted-foreground">{message}</p>}

      {rows.length > 0 && (
        <section className="rounded-lg border">
          <header className="flex items-center justify-between border-b px-4 py-2">
            <h2 className="text-sm font-medium">Results</h2>
            <span className="text-xs text-muted-foreground">{rows.length} rows</span>
          </header>
          <div className="max-h-[420px] overflow-auto">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-muted text-muted-foreground">
                <tr>
                  {columns.map((c) => (
                    <th key={c} className="px-3 py-2 font-mono">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i} className="border-t">
                    {columns.map((c) => (
                      <td key={c} className="px-3 py-2 font-mono">
                        {renderCell(r[c])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

function renderCell(v: unknown): string {
  if (v == null) return "";
  if (typeof v === "string") return v;
  try {
    return JSON.stringify(v);
  } catch {
    return String(v);
  }
}
