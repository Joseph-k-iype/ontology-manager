/**
 * Dagre layout helper for React Flow.
 *
 * The Thing Atlas + ontology canvas both feed a Dagre graph and ask
 * for node positions. We don't try to be clever — TB layout with
 * modest spacing reads well and matches the "warm parchment" theme.
 */

import dagre from "dagre";
import { Position, type Edge, type Node } from "@xyflow/react";

export interface DagreOptions {
  rankdir?: "TB" | "LR" | "BT" | "RL";
  ranksep?: number;
  nodesep?: number;
  nodeWidth?: number;
  nodeHeight?: number;
}

export function dagreLayout(
  nodes: Node[],
  edges: Edge[],
  opts: DagreOptions = {},
): { nodes: Node[]; edges: Edge[] } {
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

  const target = rankdir === "TB" ? Position.Top : Position.Left;
  const source = rankdir === "TB" ? Position.Bottom : Position.Right;

  return {
    nodes: nodes.map((n) => {
      const pos = g.node(n.id);
      if (!pos) return n;
      return {
        ...n,
        position: { x: pos.x - w / 2, y: pos.y - h / 2 },
        targetPosition: target,
        sourcePosition: source,
      };
    }),
    edges,
  };
}
