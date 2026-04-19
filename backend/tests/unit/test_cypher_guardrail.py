"""Phase 5 — Cypher read-only guardrail."""

from __future__ import annotations

import pytest

from app.config import NL2CypherGuardrails
from app.query.cypher import CypherGuardError, validate_cypher


DEFAULT_DENY = [
    r"\bCREATE\b",
    r"\bMERGE\b",
    r"\bDELETE\b",
    r"\bSET\b",
    r"\bREMOVE\b",
    r"\bDROP\b",
    r"CALL\s+db\..*write",
    r"CALL\s+algo\..*write",
]


def _rails(**overrides) -> NL2CypherGuardrails:
    return NL2CypherGuardrails(
        max_cypher_retries=2,
        query_timeout_seconds=5,
        default_limit=1000,
        read_only=True,
        deny_patterns=DEFAULT_DENY,
        **overrides,
    )


def test_accepts_read_only() -> None:
    v = validate_cypher("MATCH (c:Class) RETURN c.iri LIMIT 10", _rails())
    assert not v.injected_limit
    assert "LIMIT 10" in v.cypher


def test_injects_limit_when_missing() -> None:
    v = validate_cypher("MATCH (c:Class) RETURN c.iri", _rails())
    assert v.injected_limit
    assert v.cypher.endswith("LIMIT 1000")


def test_rejects_delete() -> None:
    with pytest.raises(CypherGuardError):
        validate_cypher("MATCH (c:Class) DETACH DELETE c", _rails())


def test_rejects_case_insensitive_create() -> None:
    with pytest.raises(CypherGuardError):
        validate_cypher("create (c:Class {iri: 'x'})", _rails())


def test_rejects_set() -> None:
    with pytest.raises(CypherGuardError):
        validate_cypher("MATCH (c:Class) SET c.deprecated = true", _rails())


def test_rejects_call_write_procedure() -> None:
    with pytest.raises(CypherGuardError):
        validate_cypher("CALL db.idx.fulltext.write('foo')", _rails())


def test_empty_query_rejected() -> None:
    with pytest.raises(CypherGuardError):
        validate_cypher("", _rails())


def test_rejects_block_comment_hiding_write() -> None:
    # Bypass attempt: hide CREATE behind a block comment so the raw regex misses it.
    # The validator must strip comments first, then either reject because the
    # remaining text is still a write, or because there's no keyword at all.
    with pytest.raises(CypherGuardError):
        validate_cypher("/* wat */ CREATE (c:Class {iri: 'x'})", _rails())


def test_rejects_line_comment_bypass() -> None:
    with pytest.raises(CypherGuardError):
        validate_cypher("MATCH (c) // then\nDELETE c", _rails())


def test_rejects_multi_statement() -> None:
    # Even if each statement alone would pass, multi-statement input is banned.
    with pytest.raises(CypherGuardError):
        validate_cypher(
            "MATCH (c:Class) RETURN c LIMIT 1; MATCH (x) RETURN x LIMIT 1",
            _rails(),
        )


def test_rejects_any_call_procedure() -> None:
    # `CALL` is hard-banned regardless of the procedure name.
    with pytest.raises(CypherGuardError):
        validate_cypher("CALL db.indexes()", _rails())


def test_rejects_load_csv() -> None:
    with pytest.raises(CypherGuardError):
        validate_cypher(
            "LOAD CSV FROM 'file:///etc/passwd' AS line RETURN line", _rails()
        )


def test_rejects_foreach() -> None:
    with pytest.raises(CypherGuardError):
        validate_cypher(
            "MATCH (c:Class) FOREACH (x IN [1] | SET c.touched = true)",
            _rails(),
        )


def test_string_literal_containing_keyword_is_fine() -> None:
    # 'DELETE' inside a quoted string should not trigger the deny list.
    v = validate_cypher(
        "MATCH (c:Class) WHERE c.label = 'DELETE FROM USERS' RETURN c LIMIT 5",
        _rails(),
    )
    assert v.cypher.endswith("LIMIT 5")


def test_unterminated_block_comment_rejected() -> None:
    with pytest.raises(CypherGuardError):
        validate_cypher("/* no close MATCH (c) RETURN c", _rails())


def test_trailing_semicolon_single_statement_ok() -> None:
    v = validate_cypher("MATCH (c:Class) RETURN c LIMIT 3;", _rails())
    assert "LIMIT 3" in v.cypher
