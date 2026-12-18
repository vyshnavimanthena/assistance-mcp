"""Every requirement in SPEC.md is mapped in TRACEABILITY.md and referenced by at least one test."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def requirement_ids(text: str) -> set[str]:
    return set(re.findall(r"\bR\d{1,2}\b", text))


def test_every_requirement_is_traced_and_tested():
    spec_ids = requirement_ids((ROOT / "SPEC.md").read_text())
    assert spec_ids == {f"R{i}" for i in range(1, 19)}

    trace_ids = requirement_ids((ROOT / "TRACEABILITY.md").read_text())
    assert spec_ids <= trace_ids, f"missing from TRACEABILITY.md: {sorted(spec_ids - trace_ids)}"

    test_text = "".join(p.read_text() for p in (ROOT / "tests").glob("test_*.py") if p.name != Path(__file__).name)
    tested_ids = requirement_ids(test_text)
    assert spec_ids <= tested_ids, f"no test references: {sorted(spec_ids - tested_ids)}"
