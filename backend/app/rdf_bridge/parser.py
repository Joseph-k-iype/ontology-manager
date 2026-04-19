"""Parse RDF input into an rdflib Graph.

rdflib is the single source of truth for RDF parsing/serialization across the
app (CLAUDE.md). Everything else consumes the Graph we produce here.
"""

from __future__ import annotations

from pathlib import Path

from rdflib import Graph
from rdflib.util import guess_format


def parse_rdf_file(path: str | Path, *, format: str | None = None) -> Graph:
    """Load a local RDF file. Format is auto-detected from the extension if not given."""
    path = Path(path)
    fmt = format or guess_format(str(path)) or "turtle"
    g = Graph()
    g.parse(source=str(path), format=fmt)
    return g


def parse_rdf_string(data: str | bytes, *, format: str = "turtle") -> Graph:
    """Parse an RDF document from a string or bytes payload."""
    g = Graph()
    g.parse(data=data, format=format)
    return g


def parse_rdf_bytes(data: bytes, *, format: str = "turtle") -> Graph:
    return parse_rdf_string(data, format=format)


__all__ = ["parse_rdf_file", "parse_rdf_string", "parse_rdf_bytes"]
