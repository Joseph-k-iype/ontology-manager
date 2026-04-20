"use client";

import "@xyflow/react/dist/style.css";

import { useMemo, useState } from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
  type NodeTypes,
} from "@xyflow/react";
import { useQuery } from "@tanstack/react-query";

import { AtlasNode, type AtlasNodeData } from "@/components/flow/atlas-node";
import { dagreLayout } from "@/components/flow/layout";
import { coreApi, projectsApi, type ThingTreeResponse } from "@/lib/api";

const PROJECT_PALETTE = [
  "#d05e2c",
  "#5a7f8a",
  "#a06b3e",
  "#557a5c",
  "#7a5c8a",
  "#a89355",
  "#345d6b",
  "#8a4a4a",
];

const nodeTypes: NodeTypes = { atlas: AtlasNode } as unknown as NodeTypes;

export default function AtlasPage() {
  const [projectId, setProjectId] = useState<number | "all">("all");
  const [depth, setDepth] = useState<number | "all">("all");

  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: () => projectsApi.list(),
  });

  const projectColors = useMemo(() => {
    const out: Record<number, string> = {};
    (projects.data ?? []).forEach((p, i) => {
      out[p.id] = PROJECT_PALETTE[i % PROJECT_PALETTE.length];
    });
    return out;
  }, [projects.data]);

  const tree = useQuery({
    queryKey: ["thing-tree", projectId, depth],
    queryFn: () =>
      coreApi.getThingTree({
        projectId: projectId === "all" ? undefined : projectId,
        depth: depth === "all" ? undefined : depth,
        limit: 2000,
      }),
  });

  const { nodes, edges } = useMemo(() => {
    const data = (tree.data as ThingTreeResponse | undefined) ?? null;
    if (!data) return { nodes: [] as Node[], edges: [] as Edge[] };

    const rfNodes: Node[] = data.nodes.map((n) => {
      const color =
        n.projectIds.length > 0 ? projectColors[n.projectIds[0]] : undefined;
      return {
        id: n.iri,
        type: "atlas",
        position: { x: 0, y: 0 },
        data: { ...n, projectColor: color } as unknown as Record<string, unknown>,
      };
    });

    const rfEdges: Edge[] = data.edges.map((e, idx) => ({
      id: `e${idx}-${e.parentIri}->${e.childIri}`,
      source: e.parentIri,
      target: e.childIri,
      animated: e.source === "auto-anchor" || e.source === "user-anchor",
      style:
        e.source === "core"
          ? { stroke: "#d05e2c", strokeWidth: 1.5 }
          : e.source === "auto-anchor"
          ? { stroke: "#b98757", strokeDasharray: "4 3" }
          : e.source === "user-anchor"
          ? { stroke: "#d05e2c", strokeDasharray: "4 3" }
          : { stroke: "rgba(40,30,25,0.35)" },
      label:
        e.source === "auto-anchor"
          ? "auto-anchor"
          : e.source === "user-anchor"
          ? "anchored"
          : undefined,
      labelStyle: { fontSize: 9, fill: "rgba(40,30,25,0.55)" },
    }));

    return dagreLayout(rfNodes, rfEdges, {
      rankdir: "TB",
      ranksep: 110,
      nodesep: 48,
      nodeWidth: 260,
      nodeHeight: 84,
    });
  }, [tree.data, projectColors]);

  const nodeCount = tree.data?.nodes.length ?? 0;
  const edgeCount = tree.data?.edges.length ?? 0;

  return (
    <div className="flex flex-col gap-6">
      <header className="flex flex-col gap-2">
        <div className="font-mono text-[11px] uppercase tracking-[0.22em] text-ink/50">
          workspace · unified
        </div>
        <h1 className="font-display text-3xl italic tracking-tight text-ink">
          Thing Atlas
        </h1>
        <p className="max-w-2xl text-sm text-ink/70">
          Every class in every project rolls up here. Six core classes
          (Thing, Event, Agent, PhysicalObject, InformationObject, Location)
          anchor the hierarchy; spokes auto-anchor their roots on import,
          and an architect can rehome any anchor from the canvas.
        </p>
      </header>

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-2">
          <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-ink/50">
            project
          </span>
          <select
            value={projectId === "all" ? "all" : String(projectId)}
            onChange={(e) =>
              setProjectId(e.target.value === "all" ? "all" : Number(e.target.value))
            }
            className="rounded border border-ink/20 bg-parchment px-2 py-1 text-sm text-ink"
          >
            <option value="all">All projects</option>
            {(projects.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2">
          <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-ink/50">
            depth
          </span>
          <select
            value={depth === "all" ? "all" : String(depth)}
            onChange={(e) =>
              setDepth(e.target.value === "all" ? "all" : Number(e.target.value))
            }
            className="rounded border border-ink/20 bg-parchment px-2 py-1 text-sm text-ink"
          >
            <option value="all">Unlimited</option>
            <option value="1">1 (core only)</option>
            <option value="2">2</option>
            <option value="3">3</option>
            <option value="5">5</option>
            <option value="8">8</option>
          </select>
        </label>
        <div className="ml-auto font-mono text-[10px] uppercase tracking-[0.2em] text-ink/50">
          {tree.isLoading
            ? "loading…"
            : `${nodeCount} nodes · ${edgeCount} edges`}
        </div>
      </div>

      <div
        className="h-[72vh] rounded-md border border-ink/15 bg-parchment/70 shadow-sm"
        style={{ minHeight: 520 }}
      >
        {tree.isError ? (
          <div className="flex h-full items-center justify-center text-sm text-ember">
            Failed to load Thing Atlas: {(tree.error as Error).message}
          </div>
        ) : (
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            fitView
            onlyRenderVisibleElements
            proOptions={{ hideAttribution: true }}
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
              nodeColor={(n) => {
                const d = n.data as unknown as AtlasNodeData | undefined;
                if (!d) return "#d05e2c";
                if (d.source === "core") return "#d05e2c";
                if (d.projectColor) return d.projectColor;
                return "rgba(40,30,25,0.35)";
              }}
              style={{ borderColor: "rgba(40,30,25,0.15)" }}
            />
          </ReactFlow>
        )}
      </div>

      <aside className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <LegendCard title="Core edge" description="solid ember — the six universal classes." color="#d05e2c" dashed={false} />
        <LegendCard title="Subclass edge" description="solid grey — explicit rdfs:subClassOf inside a spoke." color="rgba(40,30,25,0.35)" dashed={false} />
        <LegendCard title="Auto-anchor" description="dashed — synthetic edge to :Thing, created on import. Never round-trips to TTL." color="#b98757" dashed />
      </aside>
    </div>
  );
}

function LegendCard({
  title,
  description,
  color,
  dashed,
}: {
  title: string;
  description: string;
  color: string;
  dashed: boolean;
}) {
  return (
    <div className="rounded-md border border-ink/15 bg-parchment/80 p-3 text-sm">
      <div className="flex items-center gap-2">
        <span
          className="inline-block h-px w-8"
          style={{
            borderTop: `2px ${dashed ? "dashed" : "solid"} ${color}`,
          }}
        />
        <span className="font-display text-base text-ink">{title}</span>
      </div>
      <div className="mt-1 text-[12px] text-ink/60">{description}</div>
    </div>
  );
}
