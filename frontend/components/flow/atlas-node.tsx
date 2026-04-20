"use client";

import { memo } from "react";
import { Handle, Position, type NodeProps } from "@xyflow/react";

import type { ThingTreeNode } from "@/lib/api";

export type AtlasNodeData = ThingTreeNode & {
  projectColor?: string;
};

function AtlasNodeInner({ data, selected }: NodeProps<{ data: AtlasNodeData }>) {
  const d = data as unknown as AtlasNodeData;
  const isCore = d.source === "core";
  const isHub = d.source === "hub";
  const badge = isCore ? "core" : isHub ? "hub" : d.slug;

  return (
    <div
      className={[
        "group relative min-w-[220px] max-w-[320px] rounded-md border px-3 py-2 font-sans text-sm",
        "transition-all duration-200",
        isCore
          ? "border-ember/60 bg-parchment/95 shadow-[0_0_0_1px_rgba(208,94,44,0.12)_inset]"
          : isHub
          ? "border-ink/25 bg-parchment/90"
          : "border-ink/15 bg-parchment/85",
        selected ? "ring-2 ring-ember/70" : "",
      ].join(" ")}
      style={
        d.projectColor && !isCore
          ? { boxShadow: `inset 4px 0 0 ${d.projectColor}` }
          : undefined
      }
    >
      <Handle type="target" position={Position.Top} className="!h-1 !w-1 !bg-ink/30" />
      <div className="flex items-baseline justify-between gap-2">
        <div className="truncate font-display text-base leading-tight text-ink">
          {d.label ?? d.iri}
        </div>
        <span
          className={[
            "shrink-0 rounded-sm px-1.5 py-px font-mono text-[9px] uppercase tracking-[0.12em]",
            isCore ? "bg-ember/15 text-ember" : "bg-ink/8 text-ink/60",
          ].join(" ")}
        >
          {badge}
        </span>
      </div>
      {d.definition ? (
        <div className="mt-1 line-clamp-2 text-[11px] leading-snug text-ink/60">
          {d.definition}
        </div>
      ) : null}
      {d.projectIds?.length ? (
        <div className="mt-1 font-mono text-[9px] text-ink/40">
          projects: {d.projectIds.join(", ")}
        </div>
      ) : null}
      <Handle type="source" position={Position.Bottom} className="!h-1 !w-1 !bg-ink/30" />
    </div>
  );
}

export const AtlasNode = memo(AtlasNodeInner);
