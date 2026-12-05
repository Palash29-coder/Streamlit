from __future__ import annotations

import re
from pathlib import Path

import pytest

from calcaudit.pipeline import run_audit

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "data" / "samples"
EXPECTED_MD = ROOT / "docs" / "expected_findings.md"


def _parse_expected_defects(md_text: str) -> list[str]:
    """Extract bulleted or table-listed defect keywords/rule IDs from docs/expected_findings.md."""
    defects: list[str] = []
    for line in md_text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith(("-", "*")):
            item = re.sub(r"^[-*]\s*", "", s).strip()
            if item:
                defects.append(item.lower())
    return defects


def test_real_sample_dpr_regression() -> None:
    if not SAMPLES_DIR.exists() or not any(SAMPLES_DIR.iterdir()):
        pytest.skip("data/samples/ is empty or not present; skipping real-sample regression.")
    if not EXPECTED_MD.exists():
        pytest.skip("docs/expected_findings.md not present; skipping real-sample regression.")

    expected_items = _parse_expected_defects(EXPECTED_MD.read_text(encoding="utf-8"))
    if not expected_items:
        pytest.skip("No bulleted expected findings found in docs/expected_findings.md.")

    summary, _, _ = run_audit(SAMPLES_DIR)
    combined_findings_text = "\n".join(
        f"{f.rule_id} {f.category.value} {f.title} {f.description}".lower()
        for f in summary.findings
    )

    for defect in expected_items:
        assert defect in combined_findings_text, (
            f"Expected defect '{defect}' from docs/expected_findings.md not found in audit output."
        )
