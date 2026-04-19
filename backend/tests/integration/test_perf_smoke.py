"""Phase 8 — perf smoke.

Gate: a synthetic 10k-class ontology import and a class_tree query
should stay under loose targets on a dev laptop. These are smoke tests,
not microbenchmarks — they exist to flag order-of-magnitude regressions,
not to lock a number.

Budgets (dev laptop, FalkorDB localhost:6399):
    import 10k classes via upsert_class_shell ........ < 60s
    class_tree API equivalent query .................. < 1.5s

The tests are marked `slow` and skipped by default. Set `PERF=1` to run.
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

import pytest
import pytest_asyncio

from app.falkor.client import FalkorClient
from app.ontology.service import OntologyService

_PERF = os.environ.get("PERF") == "1"
_N = int(os.environ.get("PERF_N", "10000"))


@pytest_asyncio.fixture
async def onto(falkor_client: FalkorClient):
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "perf.sqlite"
        svc = OntologyService(falkor_client, db)
        await svc.init_db()
        slug = "perf-smoke"
        await falkor_client.drop_graph(f"onto:{slug}")
        await svc.create(slug=slug, role="spoke")
        yield svc, slug


@pytest.mark.skipif(not _PERF, reason="set PERF=1 to run perf smoke")
@pytest.mark.asyncio
async def test_import_and_tree_smoke(onto, falkor_client: FalkorClient) -> None:
    svc, slug = onto

    t0 = time.monotonic()
    # Shells are the fastest path (no literals), representative of bulk import.
    for i in range(_N):
        await svc.upsert_class_shell(slug, f"https://ex/Class{i:06d}")
    import_seconds = time.monotonic() - t0
    print(f"\nimport {_N} classes: {import_seconds:.2f}s")
    # Loose budget: 60s on a dev laptop.
    assert import_seconds < 60, f"import too slow: {import_seconds:.2f}s"

    t1 = time.monotonic()
    rows = await svc.class_tree(slug)
    tree_seconds = time.monotonic() - t1
    print(f"class_tree({_N} classes): {tree_seconds:.2f}s")
    assert len(rows) == _N
    assert tree_seconds < 1.5, f"class_tree too slow: {tree_seconds:.2f}s"
