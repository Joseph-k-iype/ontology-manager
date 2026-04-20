"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  api,
  projectsApi,
  queryApi,
  type OntologySummary,
  type ProjectSummary,
} from "@/lib/api";
import { FadeUp, Reveal, Rule } from "@/components/motion";

type Step = 0 | 1 | 2 | 3 | 4;

const STEPS: { n: string; title: string; hint: string }[] = [
  { n: "01", title: "Welcome", hint: "Orient" },
  { n: "02", title: "Project", hint: "Scope your work" },
  { n: "03", title: "Ontology", hint: "Pick a hub, import a spoke" },
  { n: "04", title: "Data", hint: "Point at a real table (optional)" },
  { n: "05", title: "First query", hint: "See it answer a question" },
];

export default function SetupPage() {
  const [step, setStep] = useState<Step>(0);
  const [selectedProject, setSelectedProject] = useState<ProjectSummary | null>(null);
  const [selectedOntology, setSelectedOntology] = useState<string | null>(null);

  function next() {
    setStep((s) => (Math.min(s + 1, 4) as Step));
  }
  function back() {
    setStep((s) => (Math.max(s - 1, 0) as Step));
  }

  return (
    <div className="flex flex-col gap-16 pb-16">
      <Reveal className="pt-6">
        <FadeUp>
          <div className="eyebrow mb-6">First-run wizard</div>
        </FadeUp>
        <FadeUp>
          <h1 className="max-w-3xl font-display text-4xl font-light leading-[1.04] tracking-tight text-ink md:text-6xl">
            Let's point the{" "}
            <em className="italic text-ember">semantic layer</em> at something
            real.
          </h1>
        </FadeUp>
        <FadeUp>
          <Rule className="mt-10 w-16 origin-left" />
        </FadeUp>
        <FadeUp>
          <p className="mt-6 max-w-2xl text-pretty text-base leading-relaxed text-ink/70">
            Five unhurried steps. Skip any of them — nothing here is destructive,
            and you can rerun the wizard from{" "}
            <span className="font-mono text-ember">/setup</span> at any time.
          </p>
        </FadeUp>
      </Reveal>

      <Stepper step={step} />

      <div>
        {step === 0 && <WelcomeStep onNext={next} />}
        {step === 1 && (
          <ProjectStep
            selected={selectedProject}
            onSelected={(p) => setSelectedProject(p)}
            onBack={back}
            onNext={next}
          />
        )}
        {step === 2 && (
          <OntologyStep
            project={selectedProject}
            selected={selectedOntology}
            onSelected={setSelectedOntology}
            onBack={back}
            onNext={next}
          />
        )}
        {step === 3 && (
          <DataStep
            project={selectedProject}
            ontologySlug={selectedOntology}
            onBack={back}
            onNext={next}
          />
        )}
        {step === 4 && (
          <QueryStep
            ontologySlug={selectedOntology}
            onBack={back}
          />
        )}
      </div>
    </div>
  );
}

function Stepper({ step }: { step: Step }) {
  return (
    <div className="grid grid-cols-1 gap-px overflow-hidden border border-ink/10 bg-ink/10 md:grid-cols-5">
      {STEPS.map((s, idx) => {
        const active = idx === step;
        const done = idx < step;
        return (
          <div
            key={s.n}
            className={`flex flex-col gap-1 bg-parchment p-5 transition-colors ${
              active ? "bg-parchment-deep/70" : ""
            } ${done ? "text-ink/60" : ""}`}
          >
            <span className="font-mono text-[11px] text-ember">{s.n}</span>
            <span className="font-display text-lg tracking-tight text-ink">
              {s.title}
            </span>
            <span className="font-mono text-[10px] uppercase tracking-[0.18em] text-ink/40">
              {s.hint}
            </span>
          </div>
        );
      })}
    </div>
  );
}

// -------- 01 Welcome --------

function WelcomeStep({ onNext }: { onNext: () => void }) {
  return (
    <FadeUp className="grid grid-cols-1 gap-12 md:grid-cols-[2fr_1fr]">
      <div>
        <h2 className="font-display text-2xl font-normal tracking-tight text-ink">
          What we'll do together
        </h2>
        <div className="hairline my-6" />
        <ul className="space-y-6">
          <Bullet
            n="01"
            title="Pick or create a project."
            body="Projects scope ontologies, data sources, and SHACL shapes so two teams don't bleed into each other."
          />
          <Bullet
            n="02"
            title="Attach an ontology."
            body="Reuse the seeded gist hub or import a Turtle spoke of your own. It will appear on the Thing Atlas immediately."
          />
          <Bullet
            n="03"
            title="Point at real data (optional)."
            body="Upload a CSV and let the LLM propose a binding — class, predicates, IRI template. You accept what it suggests."
          />
          <Bullet
            n="04"
            title="Ask a question."
            body="Type a natural-language query. You see the generated Cypher, the result rows, and the audit trail in PROV."
          />
        </ul>
      </div>
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-relaxed text-ink/60">
          Press{" "}
          <kbd className="rounded border border-ink/15 bg-parchment-deep/50 px-2 py-0.5 font-mono text-xs">
            ⌘K
          </kbd>{" "}
          at any time to search across every class, concept, and individual.
        </p>
        <button
          type="button"
          onClick={onNext}
          className="group relative mt-2 inline-flex items-center justify-center gap-3 bg-ink px-7 py-3 text-sm font-medium text-parchment transition-all hover:bg-ember"
        >
          Begin
          <span aria-hidden className="transition-transform group-hover:translate-x-1">→</span>
        </button>
      </div>
    </FadeUp>
  );
}

// -------- 02 Project --------

function ProjectStep({
  selected,
  onSelected,
  onBack,
  onNext,
}: {
  selected: ProjectSummary | null;
  onSelected: (p: ProjectSummary | null) => void;
  onBack: () => void;
  onNext: () => void;
}) {
  const projects = useQuery({
    queryKey: ["projects"],
    queryFn: () => projectsApi.list(),
  });
  const qc = useQueryClient();
  const [slug, setSlug] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);

  const createMut = useMutation({
    mutationFn: () =>
      projectsApi.create({
        slug,
        name: name || slug,
        description: description || null,
      }),
    onSuccess: (project) => {
      qc.invalidateQueries({ queryKey: ["projects"] });
      onSelected(project);
      setSlug("");
      setName("");
      setDescription("");
      setError(null);
    },
    onError: (e: unknown) => setError((e as Error).message),
  });

  return (
    <FadeUp className="grid grid-cols-1 gap-12 md:grid-cols-[1fr_1fr]">
      <div>
        <h2 className="font-display text-2xl font-normal tracking-tight text-ink">
          Pick a project
        </h2>
        <div className="hairline my-6" />
        {projects.isLoading && (
          <p className="font-mono text-sm text-ink/50">Reading the graph…</p>
        )}
        {projects.data && projects.data.length === 0 && (
          <p className="border border-dashed border-ink/15 bg-parchment-deep/30 p-6 text-sm text-ink/50">
            No projects yet — create one on the right.
          </p>
        )}
        {projects.data && projects.data.length > 0 && (
          <ul className="divide-y divide-ink/10 border-y border-ink/10">
            {projects.data.map((p) => {
              const active = selected?.id === p.id;
              return (
                <li key={p.id}>
                  <button
                    type="button"
                    onClick={() => onSelected(p)}
                    className={`flex w-full flex-col items-start gap-1 px-1 py-4 text-left transition-colors hover:bg-parchment-deep/40 ${
                      active ? "bg-parchment-deep/60" : ""
                    }`}
                  >
                    <div className="flex items-baseline gap-3">
                      <span className="font-display text-lg tracking-tight text-ink">
                        {p.name}
                      </span>
                      <span className="font-mono text-[11px] text-ink/50">
                        {p.slug}
                      </span>
                    </div>
                    {p.description && (
                      <span className="text-sm text-ink/60">{p.description}</span>
                    )}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </div>
      <div>
        <h2 className="font-display text-2xl font-normal tracking-tight text-ink">
          …or create a new one
        </h2>
        <div className="hairline my-6" />
        <form
          onSubmit={(e) => {
            e.preventDefault();
            createMut.mutate();
          }}
          className="flex flex-col gap-4"
        >
          <Labeled label="Slug">
            <input
              required
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
              pattern="[a-z0-9][a-z0-9_-]*"
              placeholder="patient-360"
              className="input"
            />
          </Labeled>
          <Labeled label="Name">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Patient 360"
              className="input"
            />
          </Labeled>
          <Labeled label="Description (optional)">
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={3}
              className="input"
            />
          </Labeled>
          {error && <p className="text-sm text-ember">{error}</p>}
          <button
            type="submit"
            disabled={!slug || createMut.isPending}
            className="self-start bg-ink px-5 py-2 text-sm font-medium text-parchment transition-colors hover:bg-ember disabled:opacity-50"
          >
            {createMut.isPending ? "Creating…" : "Create project"}
          </button>
        </form>
      </div>
      <div className="md:col-span-2 flex items-center justify-between pt-8">
        <button
          type="button"
          onClick={onBack}
          className="text-sm text-ink/60 underline decoration-ink/20 underline-offset-4 hover:text-ink"
        >
          ← back
        </button>
        <button
          type="button"
          onClick={onNext}
          disabled={!selected}
          className="bg-ink px-7 py-3 text-sm font-medium text-parchment transition-colors hover:bg-ember disabled:opacity-40"
        >
          Continue with {selected?.name ?? "…"}
        </button>
      </div>
    </FadeUp>
  );
}

// -------- 03 Ontology --------

function OntologyStep({
  project,
  selected,
  onSelected,
  onBack,
  onNext,
}: {
  project: ProjectSummary | null;
  selected: string | null;
  onSelected: (slug: string | null) => void;
  onBack: () => void;
  onNext: () => void;
}) {
  const ontologies = useQuery({
    queryKey: ["ontologies"],
    queryFn: api.listOntologies,
  });
  const qc = useQueryClient();
  const [attachError, setAttachError] = useState<string | null>(null);

  const attachMut = useMutation({
    mutationFn: async ({
      ontologySlug,
      role,
    }: {
      ontologySlug: string;
      role: "hub" | "spoke" | "reference";
    }) => {
      if (!project) throw new Error("no project selected");
      return projectsApi.attachOntology(project.id, ontologySlug, role);
    },
    onSuccess: (_, vars) => {
      qc.invalidateQueries({ queryKey: ["project-ontologies", project?.id] });
      onSelected(vars.ontologySlug);
      setAttachError(null);
    },
    onError: (e: unknown) => setAttachError((e as Error).message),
  });

  const attached = useQuery({
    queryKey: ["project-ontologies", project?.id],
    queryFn: () => (project ? projectsApi.listOntologies(project.id) : Promise.resolve([])),
    enabled: project !== null,
  });
  const attachedSlugs = useMemo(
    () => new Set((attached.data ?? []).map((a) => a.ontologySlug)),
    [attached.data],
  );

  return (
    <FadeUp className="grid grid-cols-1 gap-12 md:grid-cols-[2fr_1fr]">
      <div>
        <h2 className="font-display text-2xl font-normal tracking-tight text-ink">
          Attach an ontology to{" "}
          <em className="italic text-ember">{project?.name ?? "…"}</em>
        </h2>
        <div className="hairline my-6" />
        {ontologies.isLoading && (
          <p className="font-mono text-sm text-ink/50">Reading the graph…</p>
        )}
        {ontologies.data && ontologies.data.length === 0 && (
          <p className="border border-dashed border-ink/15 bg-parchment-deep/30 p-6 text-sm text-ink/50">
            No ontologies in the workspace yet. Import one from the link on the right.
          </p>
        )}
        {ontologies.data && ontologies.data.length > 0 && (
          <ul className="divide-y divide-ink/10 border-y border-ink/10">
            {ontologies.data.map((o: OntologySummary) => {
              const active = selected === o.slug;
              const isAttached = attachedSlugs.has(o.slug);
              return (
                <li key={o.slug}>
                  <div
                    className={`flex items-center justify-between gap-4 px-1 py-4 transition-colors hover:bg-parchment-deep/40 ${
                      active ? "bg-parchment-deep/60" : ""
                    }`}
                  >
                    <div className="flex flex-col gap-1">
                      <div className="flex items-baseline gap-3">
                        <span className="font-display text-lg tracking-tight text-ink">
                          {o.label ?? o.slug}
                        </span>
                        <span className="font-mono text-[11px] text-ink/50">
                          {o.slug}
                        </span>
                        <span className="font-mono text-[10px] uppercase tracking-[0.18em] text-ember">
                          {o.role}
                        </span>
                      </div>
                      <span className="font-mono text-[11px] text-ink/50">
                        {o.stats.classes} classes · {o.stats.individuals} individuals
                      </span>
                    </div>
                    {isAttached ? (
                      <button
                        type="button"
                        onClick={() => onSelected(o.slug)}
                        className="border border-ink/15 bg-parchment px-4 py-2 text-xs text-ink transition-colors hover:bg-parchment-deep/40"
                      >
                        {active ? "Selected" : "Attached — select"}
                      </button>
                    ) : (
                      <button
                        type="button"
                        disabled={!project || attachMut.isPending}
                        onClick={() =>
                          attachMut.mutate({
                            ontologySlug: o.slug,
                            role: o.role === "hub" ? "hub" : "spoke",
                          })
                        }
                        className="bg-ink px-4 py-2 text-xs font-medium text-parchment transition-colors hover:bg-ember disabled:opacity-40"
                      >
                        Attach as {o.role === "hub" ? "hub" : "spoke"}
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {attachError && <p className="mt-4 text-sm text-ember">{attachError}</p>}
      </div>
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-relaxed text-ink/60">
          Don't see what you need?
        </p>
        <Link
          href="/ontologies/new"
          className="border border-ink/15 bg-parchment px-4 py-3 text-center text-sm text-ink transition-colors hover:bg-parchment-deep/50"
        >
          Import a new ontology →
        </Link>
        <p className="mt-2 text-xs leading-relaxed text-ink/50">
          Supports Turtle, RDF/XML, JSON-LD and N-Triples. Round-trip-isomorphic
          against the exported TTL.
        </p>
      </div>
      <div className="md:col-span-2 flex items-center justify-between pt-8">
        <button
          type="button"
          onClick={onBack}
          className="text-sm text-ink/60 underline decoration-ink/20 underline-offset-4 hover:text-ink"
        >
          ← back
        </button>
        <button
          type="button"
          onClick={onNext}
          disabled={!selected}
          className="bg-ink px-7 py-3 text-sm font-medium text-parchment transition-colors hover:bg-ember disabled:opacity-40"
        >
          Continue with {selected ?? "…"}
        </button>
      </div>
    </FadeUp>
  );
}

// -------- 04 Data (optional) --------

function DataStep({
  project,
  ontologySlug,
  onBack,
  onNext,
}: {
  project: ProjectSummary | null;
  ontologySlug: string | null;
  onBack: () => void;
  onNext: () => void;
}) {
  return (
    <FadeUp className="grid grid-cols-1 gap-12 md:grid-cols-[2fr_1fr]">
      <div>
        <h2 className="font-display text-2xl font-normal tracking-tight text-ink">
          Point at real data
        </h2>
        <div className="hairline my-6" />
        <p className="text-sm leading-relaxed text-ink/70">
          Bindings connect a class in{" "}
          <em className="italic text-ember">{ontologySlug ?? "your ontology"}</em>{" "}
          to a concrete table in a database or CSV file. Three modes:
        </p>
        <ul className="mt-6 space-y-4 text-sm text-ink/70">
          <li>
            <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-ember">
              materialize
            </span>{" "}
            — rows are pulled in and written as{" "}
            <span className="font-mono">:Individual</span> nodes. Good for
            reference data.
          </li>
          <li>
            <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-ember">
              virtual
            </span>{" "}
            — nothing copied; SQL is pushed down at query time.
          </li>
          <li>
            <span className="font-mono text-[11px] uppercase tracking-[0.18em] text-ember">
              hybrid
            </span>{" "}
            — materialise only{" "}
            <span className="font-mono">iri, label, embedding</span>; fetch the
            rest on click. A good default.
          </li>
        </ul>
        <p className="mt-8 text-sm leading-relaxed text-ink/60">
          Registering a datasource needs an engine, DSN, and role — a handful of
          fields we don't want to impose during your first five minutes.
          Visit{" "}
          <Link
            href="/atlas"
            className="text-ember underline decoration-1 underline-offset-4 hover:text-ink"
          >
            the atlas
          </Link>{" "}
          when you're ready to set it up{project ? ` on ${project.name}` : ""}.
        </p>
      </div>
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-relaxed text-ink/60">
          Have a CSV handy? Let the LLM propose a class and binding from it. Run
          this on the server with a path it can read:
        </p>
        <pre className="overflow-x-auto border border-ink/10 bg-parchment-deep/30 p-4 font-mono text-[11px] leading-relaxed text-ink/70">
          {`POST /api/v1/ingest/csv-to-ontology
{
  "csvPath": "/data/patients.csv",
  "namespace": "ds"
}`}
        </pre>
        <p className="text-xs leading-relaxed text-ink/50">
          You'll get a proposal with{" "}
          <span className="font-mono">classLocal</span>,{" "}
          <span className="font-mono">pkColumn</span>, predicates, and an IRI
          template. Nothing is written until you accept it.
        </p>
      </div>
      <div className="md:col-span-2 flex items-center justify-between pt-8">
        <button
          type="button"
          onClick={onBack}
          className="text-sm text-ink/60 underline decoration-ink/20 underline-offset-4 hover:text-ink"
        >
          ← back
        </button>
        <button
          type="button"
          onClick={onNext}
          className="bg-ink px-7 py-3 text-sm font-medium text-parchment transition-colors hover:bg-ember"
        >
          Skip & continue
        </button>
      </div>
    </FadeUp>
  );
}

// -------- 05 Query --------

function QueryStep({
  ontologySlug,
  onBack,
}: {
  ontologySlug: string | null;
  onBack: () => void;
}) {
  const router = useRouter();
  const [prompt, setPrompt] = useState("");
  const runMut = useMutation({
    mutationFn: () => {
      if (!ontologySlug) throw new Error("no ontology selected");
      return queryApi.runNL(ontologySlug, prompt);
    },
  });

  return (
    <FadeUp className="grid grid-cols-1 gap-12 md:grid-cols-[3fr_2fr]">
      <div>
        <h2 className="font-display text-2xl font-normal tracking-tight text-ink">
          Ask your first question
        </h2>
        <div className="hairline my-6" />
        <p className="text-sm leading-relaxed text-ink/70">
          Type plain English. The{" "}
          <span className="font-mono text-ember">nl2cypher</span> LangGraph
          agent generates a read-only Cypher query, AST-validates it, injects a
          LIMIT, and runs it against{" "}
          <em className="italic text-ember">{ontologySlug ?? "your ontology"}</em>.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            runMut.mutate();
          }}
          className="mt-8 flex flex-col gap-3"
        >
          <textarea
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            rows={3}
            placeholder="How many classes are in this ontology?"
            className="input font-display text-lg"
          />
          <button
            type="submit"
            disabled={!prompt || !ontologySlug || runMut.isPending}
            className="self-start bg-ink px-5 py-2 text-sm font-medium text-parchment transition-colors hover:bg-ember disabled:opacity-40"
          >
            {runMut.isPending ? "Thinking…" : "Run"}
          </button>
        </form>
        {runMut.data && (
          <div className="mt-10 space-y-6">
            <div>
              <div className="eyebrow mb-2">Generated Cypher</div>
              <pre className="overflow-x-auto border border-ink/10 bg-parchment-deep/30 p-4 font-mono text-[11px] leading-relaxed text-ink/70">
                {runMut.data.cypher ?? "(no cypher)"}
              </pre>
            </div>
            <div>
              <div className="eyebrow mb-2">Explanation</div>
              <p className="text-sm leading-relaxed text-ink/70">
                {runMut.data.explanation}
              </p>
            </div>
            <div>
              <div className="eyebrow mb-2">
                Rows · {runMut.data.rowCount.toLocaleString()}
              </div>
              <pre className="max-h-[24rem] overflow-auto border border-ink/10 bg-parchment-deep/30 p-4 font-mono text-[11px] leading-relaxed text-ink/70">
                {JSON.stringify(runMut.data.rows.slice(0, 25), null, 2)}
              </pre>
            </div>
            {runMut.data.error && (
              <p className="text-sm text-ember">{runMut.data.error}</p>
            )}
          </div>
        )}
        {runMut.error && (
          <p className="mt-4 text-sm text-ember">
            {(runMut.error as Error).message}
          </p>
        )}
      </div>
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-relaxed text-ink/60">
          You're done. Recap:
        </p>
        <ul className="space-y-3 border-l border-ember pl-4 text-sm text-ink/70">
          <li>Project scoped. Ontology attached.</li>
          <li>Atlas sees every class rooted at :Thing.</li>
          <li>⌘K finds any label in the workspace.</li>
          <li>Every mutation so far is in the PROV log.</li>
        </ul>
        <div className="mt-6 flex flex-col gap-3">
          <button
            type="button"
            onClick={() => router.push("/atlas")}
            className="bg-ink px-5 py-3 text-sm font-medium text-parchment transition-colors hover:bg-ember"
          >
            Open the Thing Atlas →
          </button>
          <Link
            href="/query"
            className="border border-ink/15 bg-parchment px-5 py-3 text-center text-sm text-ink transition-colors hover:bg-parchment-deep/50"
          >
            Go to the full query workbench
          </Link>
        </div>
      </div>
      <div className="md:col-span-2 flex items-center justify-between pt-8">
        <button
          type="button"
          onClick={onBack}
          className="text-sm text-ink/60 underline decoration-ink/20 underline-offset-4 hover:text-ink"
        >
          ← back
        </button>
      </div>
    </FadeUp>
  );
}

// -------- helpers --------

function Labeled({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1">
      <span className="eyebrow">{label}</span>
      {children}
    </label>
  );
}

function Bullet({
  n,
  title,
  body,
}: {
  n: string;
  title: string;
  body: string;
}) {
  return (
    <li className="grid grid-cols-[3rem_1fr] gap-6">
      <span className="font-mono text-xs text-ember">{n}</span>
      <div>
        <div className="font-display text-lg italic text-ink">{title}</div>
        <p className="mt-2 text-sm leading-relaxed text-ink/60">{body}</p>
      </div>
    </li>
  );
}
