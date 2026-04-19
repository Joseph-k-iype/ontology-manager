"""RDF ↔ LPG translation. Governed by shared/RDF_LPG_MAPPING.md."""

from app.rdf_bridge.blank_nodes import bnode_iri
from app.rdf_bridge.iri import IRIRegistry, local_name
from app.rdf_bridge.mapper import RDFToLPGMapper
from app.rdf_bridge.parser import parse_rdf_file, parse_rdf_string
from app.rdf_bridge.serializer import LPGToRDFSerializer

__all__ = [
    "RDFToLPGMapper",
    "LPGToRDFSerializer",
    "parse_rdf_file",
    "parse_rdf_string",
    "bnode_iri",
    "IRIRegistry",
    "local_name",
]
