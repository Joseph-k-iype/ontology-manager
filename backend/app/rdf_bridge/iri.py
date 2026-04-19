"""IRI helpers + prefix registry.

Prefix expansion/contraction is strictly an API/UI concern. Internal storage
always uses full IRIs (see RDF_LPG_MAPPING.md §0).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class IRIRegistry:
    """Maps `prefix -> namespace IRI` and the reverse, for display only."""

    prefixes: dict[str, str] = field(default_factory=dict)

    def register(self, prefix: str, namespace: str) -> None:
        self.prefixes[prefix] = namespace

    def expand(self, curie: str) -> str:
        """Expand `prefix:local` to full IRI. Pass-through on full IRIs."""
        if curie.startswith("http://") or curie.startswith("https://") or curie.startswith("urn:"):
            return curie
        if ":" not in curie:
            raise ValueError(f"Not a CURIE or IRI: {curie}")
        prefix, local = curie.split(":", 1)
        ns = self.prefixes.get(prefix)
        if ns is None:
            raise ValueError(f"Unknown prefix: {prefix}")
        return ns + local

    def contract(self, iri: str) -> str:
        """Contract a full IRI to `prefix:local` if a matching namespace is registered."""
        for prefix, ns in self.prefixes.items():
            if iri.startswith(ns):
                return f"{prefix}:{iri[len(ns):]}"
        return iri


def local_name(iri: str) -> str:
    """Return the IRI's local name (fragment after `#` or final `/`)."""
    if "#" in iri:
        return iri.rsplit("#", 1)[-1]
    return iri.rsplit("/", 1)[-1]


def namespace_of(iri: str) -> str:
    """Return everything up to and including the last `#` or `/`."""
    if "#" in iri:
        return iri.rsplit("#", 1)[0] + "#"
    return iri.rsplit("/", 1)[0] + "/"
