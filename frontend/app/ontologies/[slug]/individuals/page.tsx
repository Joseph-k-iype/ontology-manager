"use client";

import { use, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  type ClassNode,
  type IndividualPayload,
  type PropertyLiteral,
} from "@/lib/api";
import { localName } from "@/lib/utils";

const XSD_STRING = "http://www.w3.org/2001/XMLSchema#string";

type LiteralRow = { property: string; value: string; datatype: string };

export default function IndividualsPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const qc = useQueryClient();
  const [selectedClass, setSelectedClass] = useState<string>("");
  const [draftIri, setDraftIri] = useState("");
  const [draftLabel, setDraftLabel] = useState("");
  const [draftLiterals, setDraftLiterals] = useState<LiteralRow[]>([
    { property: "", value: "", datatype: XSD_STRING },
  ]);
  const [feedback, setFeedback] = useState<string | null>(null);

  const classes = useQuery({
    queryKey: ["classes", slug],
    queryFn: () => api.listClasses(slug),
  });

  const individuals = useQuery({
    queryKey: ["individuals", slug, selectedClass],
    queryFn: () => api.listIndividuals(slug, selectedClass || undefined),
  });

  const classByIri = useMemo(() => {
    const m = new Map<string, ClassNode>();
    (classes.data ?? []).forEach((c) => m.set(c.iri, c));
    return m;
  }, [classes.data]);

  const upsert = useMutation({
    mutationFn: (payload: IndividualPayload) => api.upsertIndividual(slug, payload),
    onSuccess: () => {
      setFeedback("Saved.");
      setDraftIri("");
      setDraftLabel("");
      setDraftLiterals([{ property: "", value: "", datatype: XSD_STRING }]);
      qc.invalidateQueries({ queryKey: ["individuals", slug] });
    },
    onError: (e: Error) => setFeedback(`Save failed: ${e.message}`),
  });

  const del = useMutation({
    mutationFn: (iri: string) => api.deleteIndividual(slug, iri),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["individuals", slug] }),
    onError: (e: Error) => setFeedback(`Delete failed: ${e.message}`),
  });

  function onSave() {
    if (!draftIri.trim() || !selectedClass) {
      setFeedback("Pick a class and enter an IRI.");
      return;
    }
    const literals: PropertyLiteral[] = draftLiterals
      .filter((r) => r.property.trim() && r.value.trim())
      .map((r) => ({
        property: r.property.trim(),
        value: r.value,
        datatype: r.datatype || XSD_STRING,
      }));
    upsert.mutate({
      iri: draftIri.trim(),
      classes: [selectedClass],
      label: draftLabel || null,
      literals,
    });
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">
          Individuals · <span className="text-muted-foreground">{slug}</span>
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Pick a class, review instances, and add new individuals with literal
          properties.
        </p>
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-sm">
          <span className="text-muted-foreground">Class</span>
          <select
            className="w-[360px] rounded-md border bg-background px-2 py-1.5"
            value={selectedClass}
            onChange={(e) => setSelectedClass(e.target.value)}
          >
            <option value="">(all)</option>
            {(classes.data ?? []).map((c) => (
              <option key={c.iri} value={c.iri}>
                {c.label || localName(c.iri)} — {c.iri}
              </option>
            ))}
          </select>
        </label>
      </div>

      <section className="rounded-lg border">
        <header className="flex items-center justify-between border-b px-4 py-2">
          <h2 className="text-sm font-medium">Instances</h2>
          <span className="text-xs text-muted-foreground">
            {individuals.data?.length ?? 0}
          </span>
        </header>
        {individuals.isLoading ? (
          <p className="p-4 text-sm text-muted-foreground">Loading…</p>
        ) : (individuals.data?.length ?? 0) === 0 ? (
          <p className="p-4 text-sm text-muted-foreground">No individuals.</p>
        ) : (
          <ul className="divide-y">
            {individuals.data!.map((ind) => (
              <li key={ind.iri} className="flex items-center gap-3 px-4 py-2">
                <span className="font-mono text-sm">{localName(ind.iri)}</span>
                <span className="text-sm text-muted-foreground">
                  {ind.label ?? ""}
                </span>
                <span className="ml-auto flex gap-1">
                  {ind.classes.map((c) => (
                    <span
                      key={c}
                      className="rounded bg-muted px-2 py-0.5 text-xs text-muted-foreground"
                    >
                      {classByIri.get(c)?.label ?? localName(c)}
                    </span>
                  ))}
                </span>
                <button
                  className="text-xs text-destructive hover:underline disabled:opacity-50"
                  onClick={() => del.mutate(ind.iri)}
                  disabled={del.isPending}
                >
                  delete
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="rounded-lg border p-4">
        <h2 className="text-sm font-medium">New individual</h2>
        <p className="mt-1 text-xs text-muted-foreground">
          Class-specific SHACL-driven forms ship later. For now enter raw
          property IRIs. Datatypes default to xsd:string.
        </p>
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">IRI</span>
            <input
              className="rounded-md border bg-background px-2 py-1.5 font-mono text-xs"
              placeholder="https://example.com/ns/alice"
              value={draftIri}
              onChange={(e) => setDraftIri(e.target.value)}
            />
          </label>
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Label (en)</span>
            <input
              className="rounded-md border bg-background px-2 py-1.5"
              value={draftLabel}
              onChange={(e) => setDraftLabel(e.target.value)}
            />
          </label>
        </div>

        <div className="mt-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-muted-foreground">
              Datatype-property values
            </span>
            <button
              className="text-xs text-primary hover:underline"
              onClick={() =>
                setDraftLiterals((rows) => [
                  ...rows,
                  { property: "", value: "", datatype: XSD_STRING },
                ])
              }
            >
              + add row
            </button>
          </div>
          <div className="mt-2 space-y-2">
            {draftLiterals.map((row, i) => (
              <div key={i} className="grid gap-2 sm:grid-cols-[2fr_2fr_1.5fr_auto]">
                <input
                  className="rounded-md border bg-background px-2 py-1.5 font-mono text-xs"
                  placeholder="property IRI"
                  value={row.property}
                  onChange={(e) =>
                    setDraftLiterals((rows) =>
                      rows.map((r, j) =>
                        j === i ? { ...r, property: e.target.value } : r,
                      ),
                    )
                  }
                />
                <input
                  className="rounded-md border bg-background px-2 py-1.5"
                  placeholder="value"
                  value={row.value}
                  onChange={(e) =>
                    setDraftLiterals((rows) =>
                      rows.map((r, j) =>
                        j === i ? { ...r, value: e.target.value } : r,
                      ),
                    )
                  }
                />
                <input
                  className="rounded-md border bg-background px-2 py-1.5 font-mono text-xs"
                  placeholder="xsd:string"
                  value={row.datatype}
                  onChange={(e) =>
                    setDraftLiterals((rows) =>
                      rows.map((r, j) =>
                        j === i ? { ...r, datatype: e.target.value } : r,
                      ),
                    )
                  }
                />
                <button
                  className="text-xs text-destructive hover:underline"
                  onClick={() =>
                    setDraftLiterals((rows) => rows.filter((_, j) => j !== i))
                  }
                >
                  remove
                </button>
              </div>
            ))}
          </div>
        </div>

        <div className="mt-4 flex gap-2">
          <button
            className="rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground disabled:opacity-50"
            onClick={onSave}
            disabled={upsert.isPending}
          >
            Save individual
          </button>
        </div>

        {feedback && (
          <p className="mt-3 text-sm text-muted-foreground">{feedback}</p>
        )}
      </section>
    </div>
  );
}
