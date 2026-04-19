"use client";

import { use, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type ClassNode } from "@/lib/api";
import { localName } from "@/lib/utils";

type Node = ClassNode & { children: Node[] };

function buildTree(flat: ClassNode[]): Node[] {
  const byIri = new Map<string, Node>();
  for (const c of flat) byIri.set(c.iri, { ...c, children: [] });
  const roots: Node[] = [];
  for (const c of byIri.values()) {
    if (c.parent && byIri.has(c.parent)) {
      byIri.get(c.parent)!.children.push(c);
    } else {
      roots.push(c);
    }
  }
  const sortRec = (ns: Node[]) => {
    ns.sort((a, b) => a.label.localeCompare(b.label));
    ns.forEach((n) => sortRec(n.children));
  };
  sortRec(roots);
  return roots;
}

export default function ClassesPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  const qc = useQueryClient();
  const [status, setStatus] = useState<string | null>(null);
  const { data, isLoading, error } = useQuery({
    queryKey: ["classes", slug],
    queryFn: () => api.listClasses(slug),
  });

  const reason = useMutation({
    mutationFn: () => api.reason(slug),
    onSuccess: (r) => {
      setStatus(
        `Materialized ${r.entailedTriples} entailed triples · ` +
          `subclass=${r.wroteSubclassEdges}, instance=${r.wroteInstanceEdges}, rel=${r.wroteRelEdges}`,
      );
      qc.invalidateQueries({ queryKey: ["classes", slug] });
    },
    onError: (e: Error) => setStatus(`Reason failed: ${e.message}`),
  });

  if (isLoading) return <p>Loading…</p>;
  if (error) return <p className="text-destructive">Error: {(error as Error).message}</p>;
  if (!data || data.length === 0) return <p>No classes yet.</p>;

  const tree = buildTree(data);

  return (
    <div className="flex gap-6">
      <div className="min-w-[320px] flex-1">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight">
              Classes · <span className="text-muted-foreground">{slug}</span>
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {data.length.toLocaleString()} classes · reason to materialize
              transitive subClassOf and type-via-hierarchy.
            </p>
          </div>
          <button
            className="rounded-md border px-3 py-2 text-sm disabled:opacity-50"
            onClick={() => reason.mutate()}
            disabled={reason.isPending}
          >
            {reason.isPending ? "Reasoning…" : "Reason now"}
          </button>
        </div>
        {status && (
          <p className="mt-2 text-xs text-muted-foreground">{status}</p>
        )}
        <ul className="mt-6 rounded-lg border p-2">
          {tree.map((n) => (
            <TreeNode key={n.iri} node={n} depth={0} />
          ))}
        </ul>
      </div>
    </div>
  );
}

function TreeNode({ node, depth }: { node: Node; depth: number }) {
  return (
    <li>
      <div
        className="flex items-center gap-2 rounded px-2 py-1 hover:bg-muted"
        style={{ paddingLeft: `${depth * 16 + 8}px` }}
      >
        <span className="font-mono text-sm">{localName(node.iri)}</span>
        <span className="text-sm text-muted-foreground">{node.label}</span>
      </div>
      {node.children.length > 0 && (
        <ul>
          {node.children.map((c) => (
            <TreeNode key={c.iri} node={c} depth={depth + 1} />
          ))}
        </ul>
      )}
    </li>
  );
}
