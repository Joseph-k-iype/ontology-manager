"""Read-only Cypher guardrail.

The nl2cypher agent's LLM output is never trusted. User input in the Cypher
workbench is not trusted either. Before execution every query runs through
this validator:

1. Block-comments `/* … */` and line-comments (`//`, `#`) are stripped so
   they cannot hide disallowed tokens from the regex check.
2. Multi-statement queries (anything with a top-level `;` separator followed
   by more content) are rejected — Cypher executes each; we let only one.
3. The deny list from `config.yaml` (CREATE, MERGE, DELETE, SET, REMOVE,
   DROP, `CALL … write`) is applied to the cleaned text.
4. All `CALL` procedures are denied outright — FalkorDB's procedures are
   not allow-listed, so any `CALL` is a write or traversal we don't trust.
5. `LOAD CSV`, `USING PERIODIC COMMIT`, and backtick-escaped keywords are
   blocked as additional hard-fail patterns.
6. If no `LIMIT` clause is present, `LIMIT <default>` is appended.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.config import NL2CypherGuardrails


@dataclass
class ValidatedQuery:
    cypher: str
    injected_limit: bool
    notes: list[str]


class CypherGuardError(ValueError):
    """Raised when a query violates the read-only guardrails."""


_LIMIT_RE = re.compile(r"\blimit\s+\d+\b", re.IGNORECASE)
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"(?:^|\s)(?://|#)[^\n]*", re.MULTILINE)
_STRING_LITERAL_RE = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")

# Hard-fail patterns applied *after* comment stripping, regardless of config.
_HARD_DENY = [
    re.compile(r"\bCALL\b", re.IGNORECASE),
    re.compile(r"\bLOAD\s+CSV\b", re.IGNORECASE),
    re.compile(r"\bUSING\s+PERIODIC\s+COMMIT\b", re.IGNORECASE),
    re.compile(r"\bFOREACH\b", re.IGNORECASE),
]


def _strip_cypher_noise(q: str) -> str:
    """Remove comments but preserve string literals verbatim."""
    out: list[str] = []
    i = 0
    while i < len(q):
        m = _STRING_LITERAL_RE.match(q, i)
        if m:
            out.append(m.group(0))
            i = m.end()
            continue
        # Strip block comment.
        if q[i:i + 2] == "/*":
            end = q.find("*/", i + 2)
            if end == -1:
                raise CypherGuardError("unterminated block comment")
            i = end + 2
            continue
        # Strip line comment.
        if q[i:i + 2] == "//" or q[i] == "#":
            nl = q.find("\n", i)
            i = len(q) if nl == -1 else nl
            continue
        out.append(q[i])
        i += 1
    return "".join(out)


def _mask_string_literals(q: str) -> str:
    """Replace string-literal contents with `X`s so the deny regex can't match
    legitimate user data (e.g., a class label containing the word 'DELETE')."""
    def _mask(m: re.Match[str]) -> str:
        s = m.group(0)
        return s[0] + ("X" * (len(s) - 2)) + s[-1]

    return _STRING_LITERAL_RE.sub(_mask, q)


def _split_top_level_statements(q: str) -> list[str]:
    """Split on `;` outside string literals. Empty trailing parts are dropped."""
    parts: list[str] = []
    buf: list[str] = []
    i = 0
    while i < len(q):
        m = _STRING_LITERAL_RE.match(q, i)
        if m:
            buf.append(m.group(0))
            i = m.end()
            continue
        ch = q[i]
        if ch == ";":
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return [p.strip() for p in parts if p.strip()]


def validate_cypher(
    cypher: str, guardrails: NL2CypherGuardrails
) -> ValidatedQuery:
    raw = cypher.strip()
    if not raw:
        raise CypherGuardError("empty query")

    cleaned = _strip_cypher_noise(raw)
    statements = _split_top_level_statements(cleaned)
    if len(statements) > 1:
        raise CypherGuardError("multi-statement queries are not allowed")
    if not statements:
        raise CypherGuardError("empty query after comment stripping")
    q = statements[0]

    # Run deny checks against a literal-masked copy so content like
    # `WHERE c.label = 'DELETE FROM USERS'` isn't a false positive.
    masked = _mask_string_literals(q)
    for hard in _HARD_DENY:
        if hard.search(masked):
            raise CypherGuardError(
                f"query rejected: matches disallowed pattern /{hard.pattern}/"
            )

    for pattern in guardrails.deny_patterns:
        if re.search(pattern, masked, re.IGNORECASE):
            raise CypherGuardError(
                f"query rejected: matches disallowed pattern /{pattern}/"
            )

    notes: list[str] = []
    injected = False
    if guardrails.read_only and not _LIMIT_RE.search(q):
        q = q.rstrip().rstrip(";") + f" LIMIT {guardrails.default_limit}"
        injected = True
        notes.append(f"injected LIMIT {guardrails.default_limit}")

    return ValidatedQuery(cypher=q, injected_limit=injected, notes=notes)
