"use client";

import { use, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, type ShaclReport } from "@/lib/api";

const SAMPLE_SHAPES = `@prefix sh:   <http://www.w3.org/ns/shacl#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix ex:   <https://example.com/ns/> .

ex:CustomerShape
    a sh:NodeShape ;
    sh:targetClass ex:Customer ;
    sh:property [
        sh:path ex:hasEmail ;
        sh:datatype xsd:string ;
        sh:minCount 1 ;
        sh:maxCount 1 ;
        sh:pattern "^[^@]+@[^@]+\\\\.[^@]+$" ;
        sh:message "Customer must have exactly one well-formed email"
    ] .
`;

export default function ShapesPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  const qc = useQueryClient();
  const [turtle, setTurtle] = useState("");
  const [report, setReport] = useState<ShaclReport | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  const existing = useQuery({
    queryKey: ["shapes", slug],
    queryFn: async () => {
      try {
        return await api.getShapes(slug);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return { turtle: "" };
        throw e;
      }
    },
  });

  useEffect(() => {
    if (existing.data) setTurtle(existing.data.turtle || SAMPLE_SHAPES);
  }, [existing.data]);

  const save = useMutation({
    mutationFn: () => api.putShapes(slug, turtle),
    onSuccess: () => {
      setFeedback("Shapes saved.");
      qc.invalidateQueries({ queryKey: ["shapes", slug] });
    },
    onError: (e: Error) => setFeedback(`Save failed: ${e.message}`),
  });

  const del = useMutation({
    mutationFn: () => api.deleteShapes(slug),
    onSuccess: () => {
      setFeedback("Shapes deleted.");
      setTurtle("");
      qc.invalidateQueries({ queryKey: ["shapes", slug] });
    },
    onError: (e: Error) => setFeedback(`Delete failed: ${e.message}`),
  });

  const validateSaved = useMutation({
    mutationFn: () => api.validate(slug),
    onSuccess: (r) => {
      setReport(r);
      setFeedback(null);
    },
    onError: (e: Error) => {
      setReport(null);
      setFeedback(`Validation failed: ${e.message}`);
    },
  });

  const validateDraft = useMutation({
    mutationFn: () => api.validate(slug, turtle),
    onSuccess: (r) => {
      setReport(r);
      setFeedback(null);
    },
    onError: (e: Error) => {
      setReport(null);
      setFeedback(`Validation failed: ${e.message}`);
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">
          SHACL Shapes · <span className="text-muted-foreground">{slug}</span>
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Edit the TTL document, validate live against the data graph, then save.
        </p>
      </div>

      <textarea
        className="h-[360px] w-full rounded-md border bg-background p-3 font-mono text-xs"
        value={turtle}
        onChange={(e) => setTurtle(e.target.value)}
        spellCheck={false}
      />

      <div className="flex flex-wrap gap-2">
        <button
          className="rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground disabled:opacity-50"
          onClick={() => save.mutate()}
          disabled={save.isPending || !turtle.trim()}
        >
          Save shapes
        </button>
        <button
          className="rounded-md border px-3 py-2 text-sm disabled:opacity-50"
          onClick={() => validateDraft.mutate()}
          disabled={validateDraft.isPending || !turtle.trim()}
        >
          Validate draft (no save)
        </button>
        <button
          className="rounded-md border px-3 py-2 text-sm disabled:opacity-50"
          onClick={() => validateSaved.mutate()}
          disabled={validateSaved.isPending}
        >
          Validate saved
        </button>
        <button
          className="rounded-md border border-destructive px-3 py-2 text-sm text-destructive disabled:opacity-50"
          onClick={() => del.mutate()}
          disabled={del.isPending}
        >
          Delete saved shapes
        </button>
      </div>

      {feedback && <p className="text-sm text-muted-foreground">{feedback}</p>}

      {report && (
        <section className="rounded-lg border p-4">
          <header className="flex items-center gap-3">
            <span
              className={`inline-flex h-6 items-center rounded px-2 text-xs font-medium ${
                report.conforms
                  ? "bg-green-500/15 text-green-700 dark:text-green-400"
                  : "bg-destructive/15 text-destructive"
              }`}
            >
              {report.conforms ? "Conforms" : "Violations"}
            </span>
            <span className="text-sm text-muted-foreground">
              {report.violations.length} result{report.violations.length === 1 ? "" : "s"}
            </span>
          </header>

          {report.violations.length > 0 && (
            <table className="mt-4 w-full text-left text-xs">
              <thead className="text-muted-foreground">
                <tr>
                  <th className="py-1 pr-3">Focus node</th>
                  <th className="py-1 pr-3">Path</th>
                  <th className="py-1 pr-3">Severity</th>
                  <th className="py-1">Message</th>
                </tr>
              </thead>
              <tbody>
                {report.violations.map((v, i) => (
                  <tr key={i} className="border-t">
                    <td className="py-1 pr-3 font-mono">{short(v.focusNode)}</td>
                    <td className="py-1 pr-3 font-mono">{short(v.resultPath)}</td>
                    <td className="py-1 pr-3">{short(v.severity)}</td>
                    <td className="py-1">{v.message ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </div>
  );
}

function short(iri?: string): string {
  if (!iri) return "";
  const hash = iri.lastIndexOf("#");
  if (hash >= 0) return iri.slice(hash + 1);
  const slash = iri.lastIndexOf("/");
  if (slash >= 0) return iri.slice(slash + 1);
  return iri;
}
