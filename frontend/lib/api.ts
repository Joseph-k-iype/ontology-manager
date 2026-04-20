/**
 * Thin fetch wrapper around the FastAPI backend.
 *
 * `NEXT_PUBLIC_API_URL` is set in .env. Browser requests hit the public URL;
 * server-side rendering can set an internal docker DNS name via env override.
 */

const BASE_URL =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "http://localhost:8000";

export class ApiError extends Error {
  status: number;
  code?: string;
  details?: unknown;

  constructor(status: number, message: string, code?: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!res.ok) {
    let body: any = null;
    try {
      body = await res.json();
    } catch {
      /* ignore */
    }
    throw new ApiError(
      res.status,
      body?.detail?.message ?? body?.message ?? res.statusText,
      body?.detail?.code,
      body,
    );
  }

  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

// -------- Typed endpoints --------

export interface OntologySummary {
  id: number;
  slug: string;
  iri: string | null;
  role: "hub" | "spoke" | "core";
  hubSlug: string | null;
  label: string | null;
  version: string | null;
  graphKey: string;
  stats: {
    classes: number;
    object_properties: number;
    datatype_properties: number;
    individuals: number;
  };
}

export interface ClassNode {
  iri: string;
  label: string;
  definition: string | null;
  parent: string | null;
}

export interface ClassDetail {
  iri: string;
  label: string | null;
  labels: LiteralRecord[];
  comments: LiteralRecord[];
  definitions: LiteralRecord[];
  prefLabels: LiteralRecord[];
  altLabels: LiteralRecord[];
  deprecated: boolean;
  parents: string[];
}

export interface ClassUpsertPayload {
  iri: string;
  label?: string | null;
  labels?: LiteralRecord[];
  comments?: LiteralRecord[];
  definitions?: LiteralRecord[];
  prefLabels?: LiteralRecord[];
  altLabels?: LiteralRecord[];
  parents?: string[];
  deprecated?: boolean;
}

export interface ObjectPropertySummary {
  iri: string;
  label: string;
  definition: string | null;
  domain: string[];
  range: string[];
  functional: boolean;
  symmetric: boolean;
  transitive: boolean;
}

export interface ObjectPropertyUpsertPayload {
  iri: string;
  label?: string | null;
  labels?: LiteralRecord[];
  definitions?: LiteralRecord[];
  domain?: string[];
  range?: string[];
  functional?: boolean;
  inverseFunctional?: boolean;
  symmetric?: boolean;
  asymmetric?: boolean;
  transitive?: boolean;
  reflexive?: boolean;
  irreflexive?: boolean;
}

export interface DatatypePropertySummary {
  iri: string;
  label: string;
  definition: string | null;
  domain: string[];
  range: string[];
  functional: boolean;
}

export interface DatatypePropertyUpsertPayload {
  iri: string;
  label?: string | null;
  labels?: LiteralRecord[];
  definitions?: LiteralRecord[];
  domain?: string[];
  range?: string[];
  functional?: boolean;
}

export interface ShaclViolation {
  focusNode?: string;
  resultPath?: string;
  severity?: string;
  constraint?: string;
  sourceShape?: string;
  value?: string;
  message?: string;
}

export interface ShaclReport {
  conforms: boolean;
  text: string;
  reportTurtle: string;
  violations: ShaclViolation[];
}

export interface LiteralRecord {
  value: string;
  datatype?: string | null;
  lang?: string | null;
}

export interface PropertyLiteral {
  property: string;
  value: string;
  datatype?: string | null;
  lang?: string | null;
}

export interface IndividualPayload {
  iri: string;
  classes: string[];
  label?: string | null;
  labels?: LiteralRecord[];
  literals?: PropertyLiteral[];
}

export interface IndividualSummary {
  iri: string;
  label: string | null;
  classes: string[];
}

export interface IndividualDetail extends IndividualSummary {
  labels: LiteralRecord[];
  literals: PropertyLiteral[];
}

export const api = {
  listOntologies: () => request<OntologySummary[]>(`/api/v1/ontologies`),
  getOntology: (slug: string) => request<OntologySummary>(`/api/v1/ontologies/${slug}`),
  importOntology: (form: FormData) =>
    fetch(`${BASE_URL}/api/v1/ontologies/import`, { method: "POST", body: form }).then(
      async (res) => {
        if (!res.ok) {
          let body: any = null;
          try { body = await res.json(); } catch {}
          throw new ApiError(res.status, body?.detail?.message ?? res.statusText, body?.detail?.code, body);
        }
        return (await res.json()) as { ontology: OntologySummary; stats: Record<string, number> };
      },
    ),
  listClasses: (slug: string) => request<ClassNode[]>(`/api/v1/ontologies/${slug}/classes`),
  getClass: (slug: string, iri: string) =>
    request<ClassDetail>(
      `/api/v1/ontologies/${slug}/classes/detail?iri=${encodeURIComponent(iri)}`,
    ),
  upsertClass: (slug: string, payload: ClassUpsertPayload) =>
    request<ClassDetail>(`/api/v1/ontologies/${slug}/classes`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteClass: (slug: string, iri: string) =>
    request<void>(
      `/api/v1/ontologies/${slug}/classes?iri=${encodeURIComponent(iri)}`,
      { method: "DELETE" },
    ),
  listObjectProperties: (slug: string) =>
    request<ObjectPropertySummary[]>(`/api/v1/ontologies/${slug}/object-properties`),
  upsertObjectProperty: (slug: string, payload: ObjectPropertyUpsertPayload) =>
    request<{ iri: string }>(`/api/v1/ontologies/${slug}/object-properties`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteObjectProperty: (slug: string, iri: string) =>
    request<void>(
      `/api/v1/ontologies/${slug}/object-properties?iri=${encodeURIComponent(iri)}`,
      { method: "DELETE" },
    ),
  listDatatypeProperties: (slug: string) =>
    request<DatatypePropertySummary[]>(
      `/api/v1/ontologies/${slug}/datatype-properties`,
    ),
  upsertDatatypeProperty: (slug: string, payload: DatatypePropertyUpsertPayload) =>
    request<{ iri: string }>(`/api/v1/ontologies/${slug}/datatype-properties`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteDatatypeProperty: (slug: string, iri: string) =>
    request<void>(
      `/api/v1/ontologies/${slug}/datatype-properties?iri=${encodeURIComponent(iri)}`,
      { method: "DELETE" },
    ),
  deleteOntology: (slug: string) =>
    request<void>(`/api/v1/ontologies/${slug}`, { method: "DELETE" }),
  getShapes: (slug: string) =>
    request<{ turtle: string }>(`/api/v1/ontologies/${slug}/shapes`),
  putShapes: (slug: string, turtle: string) =>
    request<void>(`/api/v1/ontologies/${slug}/shapes`, {
      method: "PUT",
      body: JSON.stringify({ turtle }),
    }),
  deleteShapes: (slug: string) =>
    request<void>(`/api/v1/ontologies/${slug}/shapes`, { method: "DELETE" }),
  validate: (slug: string, turtle?: string) =>
    request<ShaclReport>(`/api/v1/ontologies/${slug}/validate`, {
      method: "POST",
      body: JSON.stringify(turtle ? { turtle } : {}),
    }),
  listIndividuals: (slug: string, classIri?: string) => {
    const qs = classIri ? `?class=${encodeURIComponent(classIri)}` : "";
    return request<IndividualSummary[]>(`/api/v1/ontologies/${slug}/individuals${qs}`);
  },
  getIndividual: (slug: string, iri: string) =>
    request<IndividualDetail>(
      `/api/v1/ontologies/${slug}/individuals/detail?iri=${encodeURIComponent(iri)}`,
    ),
  upsertIndividual: (slug: string, payload: IndividualPayload) =>
    request<IndividualDetail>(`/api/v1/ontologies/${slug}/individuals`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteIndividual: (slug: string, iri: string) =>
    request<void>(
      `/api/v1/ontologies/${slug}/individuals?iri=${encodeURIComponent(iri)}`,
      { method: "DELETE" },
    ),
  reason: (slug: string) =>
    request<{
      slug: string;
      assertedTriples: number;
      entailedTriples: number;
      wroteSubclassEdges: number;
      wroteInstanceEdges: number;
      wroteRelEdges: number;
    }>(`/api/v1/ontologies/${slug}/reason`, { method: "POST" }),
  listVersions: (slug: string) =>
    request<VersionRecord[]>(`/api/v1/ontologies/${slug}/versions`),
  snapshot: (slug: string, label: string) =>
    request<VersionRecord>(`/api/v1/ontologies/${slug}/versions`, {
      method: "POST",
      body: JSON.stringify({ label }),
    }),
  deleteVersion: (slug: string, id: number) =>
    request<void>(`/api/v1/ontologies/${slug}/versions/${id}`, {
      method: "DELETE",
    }),
  diffVersions: (slug: string, aId: number, bId: number) =>
    request<VersionDiff>(
      `/api/v1/ontologies/${slug}/versions/${aId}/diff/${bId}`,
    ),
  diffVersionAgainstCurrent: (slug: string, id: number) =>
    request<VersionDiff>(
      `/api/v1/ontologies/${slug}/versions/${id}/diff?target=current`,
    ),
  listActivities: (slug: string, limit = 100) =>
    request<ActivityRecord[]>(
      `/api/v1/ontologies/${slug}/activities?limit=${limit}`,
    ),
  listRecentActivities: (limit = 100) =>
    request<ActivityRecord[]>(`/api/v1/activities?limit=${limit}`),
};

export interface ActivityRecord {
  iri: string;
  type: string;
  targetSlug: string | null;
  targetIri: string | null;
  projectId: number | null;
  datasourceId: number | null;
  actor: string;
  role: string | null;
  startedAt: string;
  endedAt: string;
  payload: Record<string, unknown>;
}

// ---------- Phase 10: Core / Thing Atlas ----------

export interface CoreClass {
  iri: string;
  label: string;
  definition: string;
  parent: string | null;
}

export interface ThingTreeNode {
  iri: string;
  label: string | null;
  definition: string | null;
  slug: string;
  source: "core" | "spoke" | "hub";
  projectIds: number[];
  depth: number;
}

export interface ThingTreeEdge {
  parentIri: string;
  childIri: string;
  source: "core" | "subclass" | "auto-anchor" | "user-anchor";
}

export interface ThingTreeResponse {
  rootIri: string;
  projectId: number | null;
  depthLimit: number | null;
  nodeLimit: number | null;
  nodes: ThingTreeNode[];
  edges: ThingTreeEdge[];
}

export interface AnchorEdge {
  id: number;
  spokeSlug: string;
  childIri: string;
  thingIri: string;
  source: string;
  activityIri: string | null;
  createdAt: string;
}

export const coreApi = {
  listCoreClasses: () => request<CoreClass[]>("/api/v1/core/classes"),
  getThingTree: (params: { projectId?: number; depth?: number; limit?: number } = {}) => {
    const q = new URLSearchParams();
    if (params.projectId !== undefined) q.set("projectId", String(params.projectId));
    if (params.depth !== undefined) q.set("depth", String(params.depth));
    if (params.limit !== undefined) q.set("limit", String(params.limit));
    const qs = q.toString();
    return request<ThingTreeResponse>(
      `/api/v1/core/thing-tree${qs ? `?${qs}` : ""}`,
    );
  },
  rehomeAnchor: (spokeSlug: string, childIri: string, thingIri: string) =>
    request<AnchorEdge>(
      `/api/v1/core/anchors/${encodeURIComponent(spokeSlug)}`,
      {
        method: "POST",
        body: JSON.stringify({ childIri, thingIri }),
      },
    ),
  listAnchors: (spokeSlug: string) =>
    request<AnchorEdge[]>(
      `/api/v1/core/anchors/${encodeURIComponent(spokeSlug)}`,
    ),
};

export interface ProjectSummary {
  id: number;
  workspaceId: number;
  slug: string;
  name: string;
  description: string | null;
  ownerActor: string;
  createdAt: string;
}

export const projectsApi = {
  list: (workspaceId?: number) => {
    const qs = workspaceId !== undefined ? `?workspace_id=${workspaceId}` : "";
    return request<ProjectSummary[]>(`/api/v1/projects${qs}`);
  },
  create: (payload: { slug: string; name: string; description?: string | null; workspaceId?: number | null }) =>
    request<ProjectSummary>(`/api/v1/projects`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  listOntologies: (projectId: number) =>
    request<{ id: number; projectId: number; ontologySlug: string; role: string; createdAt: string }[]>(
      `/api/v1/projects/${projectId}/ontologies`,
    ),
  attachOntology: (projectId: number, ontologySlug: string, role: "hub" | "spoke" | "reference") =>
    request<{ id: number; projectId: number; ontologySlug: string; role: string; createdAt: string }>(
      `/api/v1/projects/${projectId}/ontologies`,
      { method: "POST", body: JSON.stringify({ ontologySlug, role }) },
    ),
};

export type BindingMode = "materialize" | "virtual" | "hybrid";
export type IngestStatus = "pending" | "running" | "ok" | "failed" | "schema_drift";

export interface PredicateSpecPayload {
  predicate: string;
  column: string;
  datatype?: string | null;
}

export interface BindingRecord {
  id: number;
  projectId: number;
  ontologySlug: string;
  classIri: string;
  datasourceId: number;
  mode: BindingMode;
  table: string;
  pkColumn: string;
  labelColumn: string | null;
  iriTemplate: string;
  predicates: PredicateSpecPayload[];
  refreshCron: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface BindingCreatePayload {
  classIri: string;
  ontologySlug: string;
  datasourceId: number;
  mode: BindingMode;
  table: string;
  pkColumn: string;
  labelColumn?: string | null;
  iriTemplate: string;
  predicates?: PredicateSpecPayload[];
  refreshCron?: string | null;
}

export interface IngestRunRecord {
  id: number;
  bindingId: number;
  startedAt: string;
  finishedAt: string | null;
  rowsSeen: number;
  rowsUpserted: number;
  status: IngestStatus;
  error: string | null;
}

export const bindingsApi = {
  list: (projectId: number, classIri?: string) => {
    const qs = classIri ? `?classIri=${encodeURIComponent(classIri)}` : "";
    return request<BindingRecord[]>(`/api/v1/projects/${projectId}/bindings${qs}`);
  },
  create: (projectId: number, payload: BindingCreatePayload) =>
    request<BindingRecord>(`/api/v1/projects/${projectId}/bindings`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  delete: (bindingId: number) =>
    request<void>(`/api/v1/bindings/${bindingId}`, { method: "DELETE" }),
  ingest: (bindingId: number, maxRows?: number) =>
    request<IngestRunRecord>(`/api/v1/bindings/${bindingId}/ingest`, {
      method: "POST",
      body: JSON.stringify(maxRows !== undefined ? { maxRows } : {}),
    }),
  listRuns: (bindingId: number, limit = 20) =>
    request<IngestRunRecord[]>(`/api/v1/bindings/${bindingId}/runs?limit=${limit}`),
};

export interface VersionRecord {
  id: number;
  ontologySlug: string;
  label: string;
  triples: number;
  createdAt: string;
}

export interface VersionDiff {
  added: string[];
  removed: string[];
  unchangedCount: number;
}

export interface NLQueryResult {
  slug: string;
  prompt: string;
  cypher: string | null;
  rows: Record<string, unknown>[];
  rowCount: number;
  explanation: string;
  attempts: number;
  error: string | null;
}

export interface CypherQueryResult {
  cypher: string;
  rows: Record<string, unknown>[];
  rowCount: number;
  injectedLimit: boolean;
  notes: string[];
}

export interface AlignmentCandidate {
  iri: string;
  label: string | null;
  score: number;
  justification: string;
}

export interface SuggestionRow {
  sourceIri: string;
  sourceLabel: string | null;
  candidates: AlignmentCandidate[];
}

export interface Alignment {
  id: string;
  sourceSlug: string;
  sourceIri: string;
  targetSlug: string;
  targetIri: string;
  kind: "equivalentClass" | "subClassOf" | "exactMatch" | "closeMatch" | "relatedMatch";
  status: "suggested" | "accepted" | "rejected";
  confidence: number;
  justification: string;
  assertedBy: string | null;
  createdAt: string;
  updatedAt: string;
}

export const alignmentsApi = {
  list: (source?: string, target?: string, status?: string) => {
    const qs = new URLSearchParams();
    if (source) qs.set("source", source);
    if (target) qs.set("target", target);
    if (status) qs.set("status", status);
    const q = qs.toString();
    return request<Alignment[]>(`/api/v1/alignments${q ? `?${q}` : ""}`);
  },
  create: (body: {
    sourceSlug: string;
    sourceIri: string;
    targetSlug: string;
    targetIri: string;
    kind: Alignment["kind"];
    status?: Alignment["status"];
    confidence?: number;
    justification?: string;
    assertedBy?: string | null;
  }) =>
    request<Alignment>(`/api/v1/alignments`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  setStatus: (id: string, status: Alignment["status"], assertedBy?: string | null) =>
    request<Alignment>(`/api/v1/alignments/${id}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status, assertedBy: assertedBy ?? null }),
    }),
  delete: (id: string) =>
    request<void>(`/api/v1/alignments/${id}`, { method: "DELETE" }),
  suggestions: (params: {
    source: string;
    target: string;
    sourceIri?: string;
    topK?: number;
    shortlistK?: number;
    classLimit?: number;
  }) => {
    const qs = new URLSearchParams({
      source: params.source,
      target: params.target,
    });
    if (params.sourceIri) qs.set("sourceIri", params.sourceIri);
    if (params.topK) qs.set("topK", String(params.topK));
    if (params.shortlistK) qs.set("shortlistK", String(params.shortlistK));
    if (params.classLimit) qs.set("classLimit", String(params.classLimit));
    return request<{ items: SuggestionRow[] }>(
      `/api/v1/alignments/suggestions?${qs.toString()}`,
    );
  },
  embed: (slug: string) =>
    request<{
      slug: string;
      classesTotal: number;
      classesEmbedded: number;
      classesSkipped: number;
      model: string;
    }>(`/api/v1/alignments/embed`, {
      method: "POST",
      body: JSON.stringify({ slug }),
    }),
};

export const queryApi = {
  runNL: (slug: string, prompt: string) =>
    request<NLQueryResult>(`/api/v1/query/nl`, {
      method: "POST",
      body: JSON.stringify({ slug, prompt }),
    }),
  runCypher: (slug: string, cypher: string) =>
    request<CypherQueryResult>(`/api/v1/query/cypher`, {
      method: "POST",
      body: JSON.stringify({ slug, cypher }),
    }),
};

export interface PaletteHit {
  kind: "class" | "concept" | "individual" | "ontology" | "other";
  ontologySlug: string | null;
  iri: string;
  label: string;
  subtitle: string | null;
  score: number;
}

export const searchApi = {
  palette: (q: string, limit = 20) =>
    request<PaletteHit[]>(
      `/api/v1/search/palette?q=${encodeURIComponent(q)}&limit=${limit}`,
    ),
};

export interface CSVProposalPredicate {
  predicateLocal: string;
  column: string;
  datatype: string | null;
  description: string;
}

export interface CSVProposal {
  classLocal: string;
  classLabel: string;
  classDefinition: string;
  iriTemplate: string;
  pkColumn: string;
  labelColumn: string | null;
  predicates: CSVProposalPredicate[];
  error: string | null;
}

export const ingestApi = {
  csvToOntology: (payload: {
    csvPath: string;
    namespace?: string;
    sampleRows?: number;
  }) =>
    request<CSVProposal>(`/api/v1/ingest/csv-to-ontology`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};

// ---------- Phase 14: glossary / impact / executive dashboard ----------

export type GlossaryStatusValue = "proposed" | "approved" | "deprecated";

export interface GlossaryTerm {
  iri: string;
  kind: "class" | "concept";
  ontologySlug: string;
  label: string;
  definition: string | null;
  prefLabels: string[];
  altLabels: string[];
  status: GlossaryStatusValue;
  steward: string | null;
  note: string | null;
  updatedAt: string | null;
}

export const glossaryApi = {
  list: (params: {
    q?: string;
    status?: GlossaryStatusValue;
    ontology?: string;
    kind?: "class" | "concept";
  } = {}) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.status) qs.set("status", params.status);
    if (params.ontology) qs.set("ontology", params.ontology);
    if (params.kind) qs.set("kind", params.kind);
    const q = qs.toString();
    return request<GlossaryTerm[]>(`/api/v1/glossary${q ? `?${q}` : ""}`);
  },
  setStatus: (termIri: string, status: GlossaryStatusValue, note?: string | null) =>
    request<GlossaryTerm>(
      `/api/v1/glossary/status?termIri=${encodeURIComponent(termIri)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ status, note: note ?? null }),
      },
    ),
  exportCsvUrl: (params: { q?: string; status?: GlossaryStatusValue; ontology?: string } = {}) => {
    const qs = new URLSearchParams();
    if (params.q) qs.set("q", params.q);
    if (params.status) qs.set("status", params.status);
    if (params.ontology) qs.set("ontology", params.ontology);
    const q = qs.toString();
    return `${BASE_URL}/api/v1/glossary/export.csv${q ? `?${q}` : ""}`;
  },
};

export interface ImpactDep {
  kind:
    | "subclass"
    | "individual"
    | "object_property"
    | "datatype_property"
    | "binding"
    | "alignment";
  iri: string;
  label: string | null;
  detail: string | null;
}

export interface ImpactReport {
  classIri: string;
  ontologySlug: string;
  counts: Record<string, number>;
  total: number;
  deps: ImpactDep[];
  warnings: string[];
}

export const impactApi = {
  analyzeClass: (ontology: string, iri: string, detailLimit = 25) => {
    const qs = new URLSearchParams({
      ontology,
      iri,
      detailLimit: String(detailLimit),
    });
    return request<ImpactReport>(`/api/v1/impact/class?${qs.toString()}`);
  },
};

export interface ProjectSnapshot {
  projectId: number;
  name: string;
  slug: string;
  ontologies: string[];
  bindings: number;
  lastIngest: string | null;
  healthyIngests: number;
  failedIngests: number;
}

export interface DashboardSummary {
  projects: number;
  ontologies: Record<string, number>;
  classes: number;
  individuals: number;
  bindings: number;
  alignments: Record<string, number>;
  glossary: Record<string, number>;
  ingest: Record<string, number>;
  recentActivities: ActivityRecord[];
  perProject: ProjectSnapshot[];
}

export const dashboardApi = {
  summary: (activityLimit = 25) =>
    request<DashboardSummary>(
      `/api/v1/exec/summary?activityLimit=${activityLimit}`,
    ),
};
