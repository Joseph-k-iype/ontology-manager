"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { api } from "@/lib/api";

export default function ImportOntologyPage() {
  const router = useRouter();
  const [slug, setSlug] = useState("");
  const [role, setRole] = useState<"hub" | "spoke" | "core">("spoke");
  const [hubSlug, setHubSlug] = useState("gist");
  const [label, setLabel] = useState("");
  const [format, setFormat] = useState("turtle");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.set("slug", slug);
      form.set("role", role);
      form.set("format", format);
      if (role === "spoke" && hubSlug) form.set("hub_slug", hubSlug);
      if (label) form.set("label", label);
      form.set("file", file);
      const { ontology } = await api.importOntology(form);
      router.push(`/ontologies/${ontology.slug}/classes`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-xl">
      <h1 className="text-2xl font-semibold tracking-tight">Import ontology</h1>
      <p className="mt-1 text-sm text-muted-foreground">
        Upload a Turtle / RDF-XML / JSON-LD file. Creates a named graph{" "}
        <code>onto:{slug || "your-slug"}</code> in FalkorDB.
      </p>

      <form onSubmit={onSubmit} className="mt-6 flex flex-col gap-4">
        <Labeled label="Slug">
          <input
            required
            value={slug}
            onChange={(e) => setSlug(e.target.value)}
            pattern="[a-z0-9][a-z0-9_-]*"
            placeholder="e.g. acme-sales"
            className="input"
          />
        </Labeled>

        <Labeled label="Role">
          <select value={role} onChange={(e) => setRole(e.target.value as any)} className="input">
            <option value="spoke">Spoke (domain-specific)</option>
            <option value="hub">Hub (upper ontology)</option>
            <option value="core">Core (shared vocabulary — SKOS, PROV, etc.)</option>
          </select>
        </Labeled>

        {role === "spoke" && (
          <Labeled label="Hub slug">
            <input
              value={hubSlug}
              onChange={(e) => setHubSlug(e.target.value)}
              placeholder="gist"
              className="input"
            />
          </Labeled>
        )}

        <Labeled label="Human label (optional)">
          <input value={label} onChange={(e) => setLabel(e.target.value)} className="input" />
        </Labeled>

        <Labeled label="Format">
          <select value={format} onChange={(e) => setFormat(e.target.value)} className="input">
            <option value="turtle">Turtle (.ttl)</option>
            <option value="xml">RDF/XML (.rdf / .owl)</option>
            <option value="json-ld">JSON-LD (.jsonld)</option>
            <option value="nt">N-Triples</option>
          </select>
        </Labeled>

        <Labeled label="File">
          <input
            type="file"
            required
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-sm"
          />
        </Labeled>

        {error && <p className="text-sm text-destructive">{error}</p>}

        <button
          type="submit"
          disabled={busy || !file || !slug}
          className="self-start rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground disabled:opacity-50"
        >
          {busy ? "Importing…" : "Import"}
        </button>
      </form>
    </div>
  );
}

function Labeled({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-sm font-medium">{label}</span>
      {children}
    </label>
  );
}
