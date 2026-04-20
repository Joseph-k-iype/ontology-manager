"use client";

import { useEffect, useState } from "react";

import type {
  ClassUpsertPayload,
  ObjectPropertyUpsertPayload,
} from "@/lib/api";

export type DraftClass = {
  kind: "class";
  iri: string;
  label: string;
  definition: string;
  parents: string[];
};

export type DraftObjectProperty = {
  kind: "object-property";
  iri: string;
  label: string;
  definition: string;
  domain: string[];
  range: string[];
  functional: boolean;
  cardinalityOne: boolean;
};

export type DraftDatatypeProperty = {
  kind: "datatype-property";
  iri: string;
  label: string;
  definition: string;
  domain: string[];
  range: string[];
  functional: boolean;
};

export type Draft = DraftClass | DraftObjectProperty | DraftDatatypeProperty;

interface Props {
  draft: Draft | null;
  classOptions: { iri: string; label: string }[];
  onClose: () => void;
  onSaveClass: (payload: ClassUpsertPayload) => Promise<void> | void;
  onSaveObjectProperty: (
    payload: ObjectPropertyUpsertPayload,
    opts: { cardinalityOne: boolean },
  ) => Promise<void> | void;
  onSaveDatatypeProperty: (
    payload: ObjectPropertyUpsertPayload, // reuse shape
  ) => Promise<void> | void;
}

export function CanvasDrawer({
  draft,
  classOptions,
  onClose,
  onSaveClass,
  onSaveObjectProperty,
  onSaveDatatypeProperty,
}: Props) {
  const [state, setState] = useState<Draft | null>(draft);
  const [err, setErr] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setState(draft);
    setErr(null);
  }, [draft]);

  if (!draft || !state) return null;

  async function handleSave() {
    if (!state) return;
    if (!state.iri || !state.iri.match(/^https?:\/\//i)) {
      setErr("IRI must start with http:// or https://");
      return;
    }
    try {
      setSaving(true);
      setErr(null);
      if (state.kind === "class") {
        await onSaveClass({
          iri: state.iri,
          label: state.label || null,
          definitions: state.definition
            ? [{ value: state.definition, lang: "en" }]
            : [],
          parents: state.parents,
        });
      } else if (state.kind === "object-property") {
        await onSaveObjectProperty(
          {
            iri: state.iri,
            label: state.label || null,
            definitions: state.definition
              ? [{ value: state.definition, lang: "en" }]
              : [],
            domain: state.domain,
            range: state.range,
            functional: state.functional || state.cardinalityOne,
          },
          { cardinalityOne: state.cardinalityOne },
        );
      } else {
        await onSaveDatatypeProperty({
          iri: state.iri,
          label: state.label || null,
          definitions: state.definition
            ? [{ value: state.definition, lang: "en" }]
            : [],
          domain: state.domain,
          range: state.range,
          functional: state.functional,
        });
      }
      onClose();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  const title =
    state.kind === "class"
      ? "Class"
      : state.kind === "object-property"
      ? "Object Property"
      : "Datatype Property";

  return (
    <div className="fixed inset-y-0 right-0 z-40 flex w-[420px] flex-col border-l border-ink/15 bg-parchment shadow-2xl">
      <header className="flex items-start justify-between gap-3 border-b border-ink/10 px-5 py-4">
        <div>
          <div className="font-mono text-[10px] uppercase tracking-[0.22em] text-ink/50">
            author
          </div>
          <h2 className="font-display text-xl italic tracking-tight text-ink">
            {title}
          </h2>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded border border-ink/15 px-2 py-1 font-mono text-[10px] uppercase tracking-[0.18em] text-ink/60 hover:text-ink"
        >
          close
        </button>
      </header>

      <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4 text-sm">
        <Field label="IRI" required>
          <input
            type="text"
            value={state.iri}
            onChange={(e) => setState({ ...state, iri: e.target.value } as Draft)}
            className="w-full rounded border border-ink/20 bg-parchment px-2 py-1 font-mono text-[12px] text-ink"
            placeholder="https://example.com/onto/MyClass"
          />
        </Field>

        <Field label="Label">
          <input
            type="text"
            value={state.label}
            onChange={(e) => setState({ ...state, label: e.target.value } as Draft)}
            className="w-full rounded border border-ink/20 bg-parchment px-2 py-1 text-ink"
            placeholder="human-readable name"
          />
        </Field>

        <Field label="Definition">
          <textarea
            value={state.definition}
            onChange={(e) =>
              setState({ ...state, definition: e.target.value } as Draft)
            }
            rows={3}
            className="w-full rounded border border-ink/20 bg-parchment px-2 py-1 text-ink"
            placeholder="one sentence — reads like a glossary entry."
          />
        </Field>

        {state.kind === "class" && (
          <Field label="Superclasses">
            <MultiClassSelect
              value={state.parents}
              options={classOptions}
              onChange={(parents) => setState({ ...state, parents } as Draft)}
            />
          </Field>
        )}

        {(state.kind === "object-property" ||
          state.kind === "datatype-property") && (
          <>
            <Field label="Domain">
              <MultiClassSelect
                value={state.domain}
                options={classOptions}
                onChange={(domain) =>
                  setState({ ...state, domain } as Draft)
                }
              />
            </Field>
            <Field
              label={
                state.kind === "object-property"
                  ? "Range (classes)"
                  : "Range (XSD datatype IRIs)"
              }
            >
              {state.kind === "object-property" ? (
                <MultiClassSelect
                  value={state.range}
                  options={classOptions}
                  onChange={(range) =>
                    setState({ ...state, range } as Draft)
                  }
                />
              ) : (
                <input
                  type="text"
                  value={state.range.join(", ")}
                  onChange={(e) =>
                    setState({
                      ...state,
                      range: e.target.value
                        .split(",")
                        .map((s) => s.trim())
                        .filter(Boolean),
                    } as Draft)
                  }
                  className="w-full rounded border border-ink/20 bg-parchment px-2 py-1 font-mono text-[12px] text-ink"
                  placeholder="http://www.w3.org/2001/XMLSchema#string"
                />
              )}
            </Field>

            <div className="flex flex-wrap items-center gap-4">
              <Checkbox
                checked={state.functional}
                onChange={(functional) =>
                  setState({ ...state, functional } as Draft)
                }
                label="functional"
              />
              {state.kind === "object-property" && (
                <Checkbox
                  checked={state.cardinalityOne}
                  onChange={(cardinalityOne) =>
                    setState({ ...state, cardinalityOne } as Draft)
                  }
                  label="cardinality 1 (also marks functional)"
                />
              )}
            </div>
          </>
        )}

        {err && (
          <div className="rounded border border-ember/40 bg-ember/10 px-3 py-2 text-[12px] text-ember">
            {err}
          </div>
        )}
      </div>

      <footer className="flex items-center justify-end gap-2 border-t border-ink/10 bg-parchment/80 px-5 py-3">
        <button
          type="button"
          onClick={onClose}
          className="rounded border border-ink/15 bg-parchment px-3 py-1.5 text-sm text-ink/70 hover:text-ink"
        >
          Cancel
        </button>
        <button
          type="button"
          onClick={handleSave}
          disabled={saving}
          className="rounded bg-ember px-3 py-1.5 font-display text-sm text-parchment hover:bg-ember/90 disabled:opacity-60"
        >
          {saving ? "Saving…" : "Save"}
        </button>
      </footer>
    </div>
  );
}

function Field({
  label,
  required,
  children,
}: {
  label: string;
  required?: boolean;
  children: React.ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1">
      <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-ink/55">
        {label}
        {required ? " *" : ""}
      </span>
      {children}
    </label>
  );
}

function Checkbox({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
}) {
  return (
    <label className="inline-flex items-center gap-2 text-[12px] text-ink/70">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        className="h-3.5 w-3.5 accent-ember"
      />
      {label}
    </label>
  );
}

function MultiClassSelect({
  value,
  options,
  onChange,
}: {
  value: string[];
  options: { iri: string; label: string }[];
  onChange: (v: string[]) => void;
}) {
  const byIri = new Map(options.map((o) => [o.iri, o.label]));
  function toggle(iri: string) {
    const next = value.includes(iri)
      ? value.filter((x) => x !== iri)
      : [...value, iri];
    onChange(next);
  }
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap gap-1">
        {value.length === 0 && (
          <span className="text-[11px] text-ink/45">none selected</span>
        )}
        {value.map((iri) => (
          <span
            key={iri}
            className="inline-flex items-center gap-1 rounded-sm bg-ink/6 px-1.5 py-0.5 font-mono text-[10px] text-ink/70"
          >
            {byIri.get(iri) ?? iri}
            <button
              type="button"
              onClick={() => toggle(iri)}
              className="ml-0.5 text-ink/40 hover:text-ember"
            >
              ×
            </button>
          </span>
        ))}
      </div>
      <select
        value=""
        onChange={(e) => {
          if (e.target.value) toggle(e.target.value);
          e.target.value = "";
        }}
        className="w-full rounded border border-ink/20 bg-parchment px-2 py-1 text-[12px] text-ink"
      >
        <option value="">+ add class…</option>
        {options
          .filter((o) => !value.includes(o.iri))
          .sort((a, b) => a.label.localeCompare(b.label))
          .map((o) => (
            <option key={o.iri} value={o.iri}>
              {o.label}
            </option>
          ))}
      </select>
    </div>
  );
}
