/**
 * Dagre layout helper for React Flow.
 *
 * The Thing Atlas + ontology canvas both feed a Dagre graph and ask
 * for node positions. We don't try to be clever — TB layout with
 * modest spacing reads well and matches the "warm parchment" theme.
 */

import dagre from "dagre";
import type { Edge, Node } from "@xyflow/react";

export interface DagreOptions {
  rankdir?: "TB" | "LR" | "BT" | "RL";
  ranksep?: number;
  nodesep?: number;
  nodeWidth?: number;
  nodeHeight?: number;
}

export function dagreLayout<NData = unknown, EData = unknown>(
  nodes: Node<NData>[],
  edges: Edge<EData>[],
  opts: DagreOptions = {},
): { nodes: Node<NData>[]; edges: Edge<EData>[] } {
  const g = new dagre.graphlib.Graph().setDefaultEdgeLabel(() => ({}));
  const rankdir = opts.rankdir ?? "TB";
  g.setGraph({
    rankdir,
    ranksep: opts.ranksep ?? 80,
    nodesep: opts.nodesep ?? 40,
    marginx: 24,
    marginy: 24,
  });
  const w = opts.nodeWidth ?? 220;
  const h = opts.nodeHeight ?? 76;
  for (const n of nodes) {
    g.setNode(n.id, { width: w, height: h });
  }
  for (const e of edges) {
    g.setEdge(e.source, e.target);
  }
  dagre.layout(g);

  return {
    nodes: nodes.map((n) => {
      const pos = g.node(n.id);
      return pos
        ? {
            ...n,
            position: { x: pos.x - w / 2, y: pos.y - h / 2 },
            // Keep positions stable on re-render; consumers can override.
            targetPosition: rankdir === "TB" ? "top" : "left",
            sourcePosition: rankdir === "TB" ? "bottom" : "right",
          } as Node<NData>
        : n;
    }),
    edges,
  };
}
