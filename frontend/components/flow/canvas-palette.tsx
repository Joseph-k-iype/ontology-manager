"use client";

import type { DragEvent } from "react";

export type PaletteKind = "class" | "object-property" | "datatype-property";

interface PaletteItem {
  kind: PaletteKind;
  title: string;
  description: string;
  accent: "ink" | "ember" | "dashed";
}

const ITEMS: PaletteItem[] = [
  {
    kind: "class",
    title: "Class",
    description: "owl:Class — a category of things.",
    accent: "ink",
  },
  {
    kind: "object-property",
    title: "Object Property",
    description: "owl:ObjectProperty — a relation between two classes.",
    accent: "ember",
  },
  {
    kind: "datatype-property",
    title: "Datatype Property",
    description: "owl:DatatypeProperty — a literal-valued attribute.",
    accent: "dashed",
  },
];

function onDragStart(e: DragEvent<HTMLDivElement>, kind: PaletteKind) {
  e.dataTransfer.setData("application/reactflow", kind);
  e.dataTransfer.effectAllowed = "move";
}

export function CanvasPalette() {
  return (
    <aside className="flex w-56 shrink-0 flex-col gap-3 border-r border-ink/15 bg-parchment/60 p-4">
      <div className="font-mono text-[10px] uppercase tracking-[0.22em] text-ink/50">
        palette
      </div>
      <div className="text-[11px] text-ink/60">
        drag onto canvas to author.
      </div>
      <div className="flex flex-col gap-2">
        {ITEMS.map((item) => (
          <div
            key={item.kind}
            draggable
            onDragStart={(e) => onDragStart(e, item.kind)}
            className={[
              "group cursor-grab rounded-md border px-3 py-2 transition-colors active:cursor-grabbing",
              item.accent === "ember"
                ? "border-ember/50 bg-ember/5 hover:bg-ember/10"
                : item.accent === "dashed"
                ? "border-dashed border-ink/30 bg-parchment/70 hover:bg-parchment/90"
                : "border-ink/25 bg-parchment/80 hover:bg-parchment/95",
            ].join(" ")}
          >
            <div className="font-display text-[15px] text-ink">{item.title}</div>
            <div className="mt-0.5 text-[11px] leading-snug text-ink/55">
              {item.description}
            </div>
          </div>
        ))}
      </div>
      <div className="mt-auto space-y-1 font-mono text-[10px] uppercase tracking-[0.2em] text-ink/40">
        <div>drag edge · subclassOf</div>
        <div>click node · edit</div>
      </div>
    </aside>
  );
}
