"use client";

import { memo } from "react";
import { Handle, Position, type NodeProps } from "@xyflow/react";

export interface ClassNodeData {
  iri: string;
  label: string;
  definition?: string | null;
  deprecated?: boolean;
  isNew?: boolean;
}

function ClassNodeInner({ data, selected }: NodeProps) {
  const d = data as unknown as ClassNodeData;
  return (
    <div
      className={[
        "relative min-w-[200px] max-w-[300px] rounded-md border px-3 py-2 font-sans text-sm",
        "bg-parchment/90 border-ink/20",
        selected ? "ring-2 ring-ember/70" : "",
        d.isNew ? "border-dashed border-ember/60 bg-ember/5" : "",
        d.deprecated ? "opacity-60" : "",
      ].join(" ")}
    >
      <Handle type="target" position={Position.Top} className="!h-1 !w-1 !bg-ink/30" />
      <div className="flex items-baseline justify-between gap-2">
        <div className="truncate font-display text-base leading-tight text-ink">
          {d.label}
        </div>
        <span className="shrink-0 rounded-sm bg-ink/8 px-1.5 py-px font-mono text-[9px] uppercase tracking-[0.12em] text-ink/60">
          class
        </span>
      </div>
      {d.definition ? (
        <div className="mt-1 line-clamp-2 text-[11px] leading-snug text-ink/60">
          {d.definition}
        </div>
      ) : null}
      <Handle type="source" position={Position.Bottom} className="!h-1 !w-1 !bg-ink/30" />
    </div>
  );
}

export const ClassNode = memo(ClassNodeInner);
