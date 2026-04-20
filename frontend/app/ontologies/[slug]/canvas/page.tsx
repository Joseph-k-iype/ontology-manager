"use client";

import "@xyflow/react/dist/style.css";

import { use, useCallback, useMemo, useState, type DragEvent } from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeTypes,
} from "@xyflow/react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ClassNode, type ClassNodeData } from "@/components/flow/class-node";
import { PropertyNode, type PropertyNodeData } from "@/components/flow/property-node";
import { CanvasPalette, type PaletteKind } from "@/components/flow/canvas-palette";
import { CanvasDrawer, type Draft } from "@/components/flow/canvas-drawer";
import { dagreLayout } from "@/components/flow/layout";
import {
  api,
  type ClassNode as ApiClassNode,
  type ClassUpsertPayload,
  type ObjectPropertyUpsertPayload,
} from "@/lib/api";
import { localName } from "@/lib/utils";

const nodeTypes: NodeTypes = {
  class: ClassNode,
  property: PropertyNode,
} as unknown as NodeTypes;

const DEFAULT_NAMESPACE = "https://example.com/onto/";

function makeIriFromLabel(label: string): string {
  const slug = label.trim().replace(/[^a-zA-Z0-9]+/g, "");
  if (!slug) return "";
  return `${DEFAULT_NAMESPACE}${slug.charAt(0).toUpperCase()}${slug.slice(1)}`;
}

function Inner({ slug }: { slug: string }) {
  const qc = useQueryClient();
  const { screenToFlowPosition } = useReactFlow();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  const classes = useQuery({
    queryKey: ["classes", slug],
    queryFn: () => api.listClasses(slug),
  });
  const objectProps = useQuery({
    queryKey: ["object-properties", slug],
    queryFn: () => api.listObjectProperties(slug),
  });
  const datatypeProps = useQuery({
    queryKey: ["datatype-properties", slug],
    queryFn: () => api.listDatatypeProperties(slug),
  });

  const classOptions = useMemo(
    () =>
      (classes.data ?? []).map((c) => ({
        iri: c.iri,
        label: c.label || localName(c.iri),
      })),
    [classes.data],
  );

  const { nodes, edges } = useMemo(() => {
    const classList: ApiClassNode[] = classes.data ?? [];
    const rfNodes: Node[] = [];
    const rfEdges: Edge[] = [];
    const seen = new Set<string>();

    for (const c of classList) {
      if (seen.has(c.iri)) continue;
      seen.add(c.iri);
      rfNodes.push({
        id: c.iri,
        type: "class",
        position: { x: 0, y: 0 },
        data: {
          iri: c.iri,
          label: c.label || localName(c.iri),
          definition: c.definition,
        } satisfies ClassNodeData as unknown as Record<string, unknown>,
      });
    }
    for (const c of classList) {
      if (c.parent && seen.has(c.parent)) {
        rfEdges.push({
          id: `sc:${c.iri}->${c.parent}`,
          source: c.iri,
          target: c.parent,
          label: "subClassOf",
          labelStyle: { fontSize: 9, fill: "rgba(40,30,25,0.55)" },
          style: { stroke: "rgba(40,30,25,0.35)", strokeWidth: 1.2 },
        });
      }
    }

    for (const p of objectProps.data ?? []) {
      const id = `op:${p.iri}`;
      if (seen.has(id)) continue;
      seen.add(id);
      rfNodes.push({
        id,
        type: "property",
        position: { x: 0, y: 0 },
        data: {
          iri: p.iri,
          label: p.label,
          kind: "object",
          functional: p.functional,
          symmetric: p.symmetric,
          transitive: p.transitive,
        } satisfies PropertyNodeData as unknown as Record<string, unknown>,
      });
      for (const d of p.domain) {
        if (seen.has(d)) {
          rfEdges.push({
            id: `dom:${p.iri}->${d}`,
            source: id,
            target: d,
            label: "domain",
            labelStyle: { fontSize: 9, fill: "rgba(208,94,44,0.7)" },
            style: { stroke: "rgba(208,94,44,0.55)", strokeWidth: 1.1 },
          });
        }
      }
      for (const r of p.range) {
        if (seen.has(r)) {
          rfEdges.push({
            id: `rng:${p.iri}->${r}`,
            source: id,
            target: r,
            label: "range",
            labelStyle: { fontSize: 9, fill: "rgba(208,94,44,0.7)" },
            style: { stroke: "rgba(208,94,44,0.55)", strokeWidth: 1.1 },
          });
        }
      }
    }

    for (const p of datatypeProps.data ?? []) {
      const id = `dp:${p.iri}`;
      if (seen.has(id)) continue;
      seen.add(id);
      rfNodes.push({
        id,
        type: "property",
        position: { x: 0, y: 0 },
        data: {
          iri: p.iri,
          label: p.label,
          kind: "datatype",
          functional: p.functional,
        } satisfies PropertyNodeData as unknown as Record<string, unknown>,
      });
      for (const d of p.domain) {
        if (seen.has(d)) {
          rfEdges.push({
            id: `dom:${p.iri}->${d}`,
            source: id,
            target: d,
            label: "domain",
            labelStyle: { fontSize: 9, fill: "rgba(40,30,25,0.5)" },
            style: {
              stroke: "rgba(40,30,25,0.35)",
              strokeDasharray: "4 3",
              strokeWidth: 1,
            },
          });
        }
      }
    }

    return dagreLayout(rfNodes, rfEdges, {
      rankdir: "TB",
      ranksep: 110,
      nodesep: 48,
      nodeWidth: 240,
      nodeHeight: 80,
    });
  }, [classes.data, objectProps.data, datatypeProps.data]);

  const upsertClass = useMutation({
    mutationFn: (payload: ClassUpsertPayload) => api.upsertClass(slug, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["classes", slug] });
      setStatus("Saved class.");
    },
  });

  const upsertObjectProperty = useMutation({
    mutationFn: (payload: ObjectPropertyUpsertPayload) =>
      api.upsertObjectProperty(slug, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["object-properties", slug] });
      setStatus("Saved object property.");
    },
  });

  const upsertDatatypeProperty = useMutation({
    mutationFn: (payload: ObjectPropertyUpsertPayload) =>
      api.upsertDatatypeProperty(slug, payload),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["datatype-properties", slug] });
      setStatus("Saved datatype property.");
    },
  });

  const onDragOver = useCallback((e: DragEvent) => {
    e.preventDefault();
    e.dataTransfer.dropEffect = "move";
  }, []);

  const onDrop = useCallback(
    (e: DragEvent) => {
      e.preventDefault();
      const kind = e.dataTransfer.getData("application/reactflow") as PaletteKind;
      if (!kind) return;
      const pos = screenToFlowPosition({ x: e.clientX, y: e.clientY });
      void pos;
      if (kind === "class") {
        setDraft({
          kind: "class",
          iri: "",
          label: "",
          definition: "",
          parents: [],
        });
      } else if (kind === "object-property") {
        setDraft({
          kind: "object-property",
          iri: "",
          label: "",
          definition: "",
          domain: [],
          range: [],
          functional: false,
          cardinalityOne: false,
        });
      } else {
        setDraft({
          kind: "datatype-property",
          iri: "",
          label: "",
          definition: "",
          domain: [],
          range: ["http://www.w3.org/2001/XMLSchema#string"],
          functional: false,
        });
      }
    },
    [screenToFlowPosition],
  );

  const onConnect = useCallback(
    async (conn: Connection) => {
      if (!conn.source || !conn.target) return;
      const src = conn.source;
      const tgt = conn.target;
      if (src === tgt) return;
      if (src.startsWith("op:") || src.startsWith("dp:")) {
        setStatus(
          "Properties can't have subclasses — set their domain/range in the drawer.",
        );
        return;
      }
      if (tgt.startsWith("op:") || tgt.startsWith("dp:")) {
        setStatus(
          "Drop an edge onto a property from the drawer, not the canvas.",
        );
        return;
      }
      const existing = (classes.data ?? []).find((c) => c.iri === src);
      const currentParents = existing?.parent ? [existing.parent] : [];
      if (currentParents.includes(tgt)) return;
      try {
        await api.upsertClass(slug, {
          iri: src,
          parents: [...currentParents, tgt],
        });
        qc.invalidateQueries({ queryKey: ["classes", slug] });
        setStatus(`Connected ${localName(src)} → subClassOf → ${localName(tgt)}`);
      } catch (e) {
        setStatus(`Connect failed: ${(e as Error).message}`);
      }
    },
    [classes.data, qc, slug],
  );

  async function handleSaveClass(payload: ClassUpsertPayload) {
    if (!payload.iri) {
      payload.iri = makeIriFromLabel(payload.label ?? "");
    }
    await upsertClass.mutateAsync(payload);
  }

  async function handleSaveObjectProperty(
    payload: ObjectPropertyUpsertPayload,
    _opts: { cardinalityOne: boolean },
  ) {
    if (!payload.iri) {
      payload.iri = makeIriFromLabel(payload.label ?? "");
    }
    await upsertObjectProperty.mutateAsync(payload);
  }

  async function handleSaveDatatypeProperty(
    payload: ObjectPropertyUpsertPayload,
  ) {
    if (!payload.iri) {
      payload.iri = makeIriFromLabel(payload.label ?? "");
    }
    await upsertDatatypeProperty.mutateAsync(payload);
  }

  function onNodeClick(_: unknown, node: Node) {
    const id = node.id as string;
    if (id.startsWith("op:")) {
      const iri = id.slice(3);
      const p = (objectProps.data ?? []).find((x) => x.iri === iri);
      if (!p) return;
      setDraft({
        kind: "object-property",
        iri: p.iri,
        label: p.label,
        definition: p.definition ?? "",
        domain: [...p.domain],
        range: [...p.range],
        functional: p.functional,
        cardinalityOne: p.functional,
      });
    } else if (id.startsWith("dp:")) {
      const iri = id.slice(3);
      const p = (datatypeProps.data ?? []).find((x) => x.iri === iri);
      if (!p) return;
      setDraft({
        kind: "datatype-property",
        iri: p.iri,
        label: p.label,
        definition: p.definition ?? "",
        domain: [...p.domain],
        range: [...p.range],
        functional: p.functional,
      });
    } else {
      const c = (classes.data ?? []).find((x) => x.iri === id);
      if (!c) return;
      setDraft({
        kind: "class",
        iri: c.iri,
        label: c.label,
        definition: c.definition ?? "",
        parents: c.parent ? [c.parent] : [],
      });
    }
  }

  const nodeCount = nodes.length;
  const edgeCount = edges.length;

  return (
    <div className="flex flex-col gap-4">
      <header className="flex items-baseline justify-between gap-3">
        <div>
          <div className="font-mono text-[11px] uppercase tracking-[0.22em] text-ink/50">
            ontology · {slug}
          </div>
          <h1 className="font-display text-3xl italic tracking-tight text-ink">
            Canvas
          </h1>
          <p className="mt-1 max-w-2xl text-sm text-ink/65">
            Drag from the palette to author; drag from one class onto another
            to assert rdfs:subClassOf. Click any node to edit. Every save is
            PROV-O recorded.
          </p>
        </div>
        <div className="font-mono text-[10px] uppercase tracking-[0.2em] text-ink/50">
          {classes.isLoading ? "loading…" : `${nodeCount} nodes · ${edgeCount} edges`}
        </div>
      </header>

      {status && (
        <div className="rounded border border-ink/15 bg-parchment/70 px-3 py-2 text-[12px] text-ink/70">
          {status}
        </div>
      )}

      <div className="flex h-[70vh] overflow-hidden rounded-md border border-ink/15 bg-parchment/70 shadow-sm"
           style={{ minHeight: 560 }}>
        <CanvasPalette />
        <div className="relative flex-1" onDrop={onDrop} onDragOver={onDragOver}>
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            fitView
            onlyRenderVisibleElements
            proOptions={{ hideAttribution: true }}
            onConnect={onConnect}
            onNodeClick={onNodeClick}
            defaultEdgeOptions={{ type: "default" }}
          >
            <Background
              variant={BackgroundVariant.Dots}
              gap={24}
              size={1}
              color="rgba(40,30,25,0.08)"
            />
            <Controls className="!border-ink/15 !bg-parchment/90" />
            <MiniMap
              pannable
              zoomable
              maskColor="rgba(248,241,225,0.65)"
              style={{ borderColor: "rgba(40,30,25,0.15)" }}
            />
          </ReactFlow>
        </div>
      </div>

      <CanvasDrawer
        draft={draft}
        classOptions={classOptions}
        onClose={() => setDraft(null)}
        onSaveClass={handleSaveClass}
        onSaveObjectProperty={handleSaveObjectProperty}
        onSaveDatatypeProperty={handleSaveDatatypeProperty}
      />
    </div>
  );
}

export default function CanvasPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  return (
    <ReactFlowProvider>
      <Inner slug={slug} />
    </ReactFlowProvider>
  );
}
