"""nl2cypher LangGraph agent.

Flow:

    START
      → load_schema          (pulls the cached schema summary)
      → generate_cypher      (LLM call)
      → validate_cypher      (regex allowlist + LIMIT injection)
      → (if invalid && attempts < N) → fix_cypher → validate_cypher
      → execute_cypher       (FalkorDB, 5s timeout)
      → format_result
    END

The LLM output is never trusted directly — `validate_cypher` is the gate
and it's 100% deterministic (regex + LIMIT injection). A retry lets the
LLM recover from bad output, but after `max_cypher_retries` we hard-fail.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.config import AppConfig
from app.core.logging import get_logger
from app.llm.client import LLMClient
from app.llm.schema_context import SchemaContextBuilder
from app.ontology.service import OntologyService
from app.query.cypher import CypherGuardError, validate_cypher
from app.query.executor import CypherExecutor

log = get_logger(__name__)


class NL2CypherState(TypedDict, total=False):
    slug: str
    prompt: str
    schema_summary: str
    cypher: str
    validated_cypher: str
    inject_notes: list[str]
    attempts: int
    last_error: str
    rows: list[dict[str, Any]]
    row_count: int
    explanation: str


@dataclass
class NL2CypherResult:
    slug: str
    prompt: str
    cypher: str | None
    rows: list[dict[str, Any]]
    row_count: int
    explanation: str
    attempts: int
    error: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "prompt": self.prompt,
            "cypher": self.cypher,
            "rows": self.rows,
            "rowCount": self.row_count,
            "explanation": self.explanation,
            "attempts": self.attempts,
            "error": self.error,
        }


class NL2CypherAgent:
    def __init__(
        self,
        config: AppConfig,
        llm: LLMClient,
        ontology: OntologyService,
        schema_builder: SchemaContextBuilder,
        executor: CypherExecutor,
    ) -> None:
        self._config = config
        self._llm = llm
        self._ontology = ontology
        self._schema = schema_builder
        self._executor = executor
        self._graph = self._build_graph()

    def _build_graph(self):
        g: StateGraph = StateGraph(NL2CypherState)
        g.add_node("load_schema", self._load_schema)
        g.add_node("generate_cypher", self._generate_cypher)
        g.add_node("validate_cypher", self._validate_cypher)
        g.add_node("fix_cypher", self._fix_cypher)
        g.add_node("execute_cypher", self._execute_cypher)
        g.add_node("format_result", self._format_result)

        g.add_edge(START, "load_schema")
        g.add_edge("load_schema", "generate_cypher")
        g.add_edge("generate_cypher", "validate_cypher")
        g.add_conditional_edges(
            "validate_cypher",
            self._branch_after_validate,
            {
                "ok": "execute_cypher",
                "retry": "fix_cypher",
                "fail": "format_result",
            },
        )
        g.add_edge("fix_cypher", "validate_cypher")
        g.add_edge("execute_cypher", "format_result")
        g.add_edge("format_result", END)
        return g.compile()

    async def run(self, slug: str, prompt: str) -> NL2CypherResult:
        final = await self._graph.ainvoke({"slug": slug, "prompt": prompt, "attempts": 0})
        err = final.get("last_error") or None
        return NL2CypherResult(
            slug=slug,
            prompt=prompt,
            cypher=final.get("validated_cypher") or final.get("cypher"),
            rows=final.get("rows", []),
            row_count=int(final.get("row_count", 0)),
            explanation=final.get("explanation", ""),
            attempts=int(final.get("attempts", 0)),
            error=err,
        )

    # ---- nodes -----------------------------------------------------------

    async def _load_schema(self, state: NL2CypherState) -> NL2CypherState:
        slug = state["slug"]
        ctx = await self._schema.get(slug)
        return {"schema_summary": ctx.summary}

    async def _generate_cypher(self, state: NL2CypherState) -> NL2CypherState:
        slug = state["slug"]
        messages = [
            {
                "role": "system",
                "content": (
                    "You translate natural-language questions into read-only "
                    "Cypher queries that run on a FalkorDB labeled property graph. "
                    "Rules: (1) Output ONLY the Cypher — no prose, no backticks. "
                    "(2) Never use CREATE, MERGE, DELETE, SET, REMOVE, DROP, or "
                    "any write procedure. (3) Prefer matching by `iri` property. "
                    "(4) Class nodes carry label :Class; Individual nodes carry "
                    ":Individual; Object property assertions are modeled as "
                    "(:Individual)-[:REL {property: <iri>}]->(:Individual). "
                    "(5) Literal properties are inlined on :Individual nodes. "
                    "(6) Respect a LIMIT — if the user doesn't imply one, "
                    "the system injects LIMIT 1000.\n\n"
                    "Schema summary for the ontology follows.\n\n"
                    + state.get("schema_summary", "")
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Ontology: {slug}\nQuestion: {state['prompt']}\n"
                    "Write a single Cypher query that answers it."
                ),
            },
        ]
        result = await self._llm.chat("nl2cypher", messages)
        cypher = _strip_fences(result.content)
        return {"cypher": cypher}

    async def _validate_cypher(self, state: NL2CypherState) -> NL2CypherState:
        try:
            validated = validate_cypher(
                state["cypher"], self._config.guardrails.nl2cypher
            )
            return {
                "validated_cypher": validated.cypher,
                "inject_notes": validated.notes,
                "last_error": "",
            }
        except CypherGuardError as exc:
            return {"last_error": str(exc), "validated_cypher": ""}

    def _branch_after_validate(self, state: NL2CypherState) -> str:
        if state.get("validated_cypher"):
            return "ok"
        attempts = int(state.get("attempts", 0))
        if attempts >= self._config.guardrails.nl2cypher.max_cypher_retries:
            return "fail"
        return "retry"

    async def _fix_cypher(self, state: NL2CypherState) -> NL2CypherState:
        messages = [
            {
                "role": "system",
                "content": (
                    "Your previous Cypher was rejected by the safety validator. "
                    "Produce a read-only replacement that answers the same "
                    "question. Output ONLY the Cypher, no prose, no fences.\n\n"
                    "Schema summary:\n" + state.get("schema_summary", "")
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Question: {state['prompt']}\n"
                    f"Bad Cypher:\n{state.get('cypher', '')}\n"
                    f"Validator error: {state.get('last_error', '')}"
                ),
            },
        ]
        result = await self._llm.chat("nl2cypher", messages)
        return {
            "cypher": _strip_fences(result.content),
            "attempts": int(state.get("attempts", 0)) + 1,
        }

    async def _execute_cypher(self, state: NL2CypherState) -> NL2CypherState:
        slug = state["slug"]
        ont = await self._ontology.get_by_slug(slug)
        q = self._config.guardrails.nl2cypher
        try:
            result = await self._executor.run(
                ont.graph_key(),
                state["validated_cypher"],
                timeout_seconds=q.query_timeout_seconds,
            )
            return {"rows": result.rows, "row_count": result.row_count}
        except Exception as exc:  # noqa: BLE001 — executor surfaces driver errors
            return {
                "rows": [],
                "row_count": 0,
                "last_error": f"execution failed: {exc}",
            }

    async def _format_result(self, state: NL2CypherState) -> NL2CypherState:
        if state.get("last_error"):
            explanation = f"Query did not run: {state['last_error']}"
        else:
            notes = state.get("inject_notes") or []
            hint = f" ({'; '.join(notes)})" if notes else ""
            explanation = f"Returned {state.get('row_count', 0)} row(s){hint}."
        return {"explanation": explanation}


_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$", re.MULTILINE)


def _strip_fences(text: str) -> str:
    cleaned = _FENCE_RE.sub("", text).strip()
    return cleaned
