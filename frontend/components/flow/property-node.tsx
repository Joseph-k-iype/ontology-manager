"use client";

import { memo } from "react";
import { Handle, Position, type NodeProps } from "@xyflow/react";

export interface PropertyNodeData {
  iri: string;
  label: string;
  kind: "object" | "datatype";
  functional?: boolean;
  symmetric?: boolean;
  transitive?: boolean;
}

function PropertyNodeInner({ data, selected }: NodeProps) {
  const d = data as unknown as PropertyNodeData;
  const isObj = d.kind === "object";
  const tag = isObj ? "obj-prop" : "data-prop";
  const flags: string[] = [];
  if (d.functional) flags.push("func");
  if (d.symmetric) flags.push("sym");
  if (d.transitive) flags.push("trans");

  return (
    <div
      className={[
        "relative min-w-[180px] max-w-[260px] rounded-sm border px-3 py-1.5 font-sans text-sm",
        isObj
          ? "bg-parchment/85 border-ink/25"
          : "bg-parchment/80 border-ink/20 border-dashed",
        selected ? "ring-2 ring-ember/70" : "",
      ].join(" ")}
    >
      <Handle type="target" position={Position.Top} className="!h-1 !w-1 !bg-ink/30" />
      <div className="flex items-baseline justify-between gap-2">
        <div className="truncate font-display italic text-sm leading-tight text-ink">
          {d.label}
        </div>
        <span className="shrink-0 rounded-sm bg-ink/8 px-1.5 py-px font-mono text-[9px] uppercase tracking-[0.12em] text-ink/60">
          {tag}
        </span>
      </div>
      {flags.length > 0 && (
        <div className="mt-1 font-mono text-[9px] uppercase tracking-[0.16em] text-ink/50">
          {flags.join(" · ")}
        </div>
      )}
      <Handle type="source" position={Position.Bottom} className="!h-1 !w-1 !bg-ink/30" />
    </div>
  );
}

export const PropertyNode = memo(PropertyNodeInner);
