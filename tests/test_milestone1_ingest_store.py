from __future__ import annotations

from pathlib import Path

import openpyxl
import pymupdf
import pytest
from docx import Document
from pptx import Presentation

from calcaudit.ingest.loader import ingest_folder
from calcaudit.models import (
    AuditSummary,
    EvidencePointer,
    Fact,
    Finding,
    FindingCategory,
    PageType,
    ReviewStatus,
    Severity,
)
from calcaudit.store.sqlite_store import SQLiteStore


def test_finding_requires_two_pointers_or_recomputation() -> None:
    with pytest.raises(ValueError, match="two evidence pointers"):
        Finding(
            category=FindingCategory.CONFLICTING_INFORMATION,
            engine="reconciliation",
            rule_id="REC-001",
            severity=Severity.MAJOR,
            title="Single pointer without recomputation",
            description="Invalid finding",
            evidence_a=EvidencePointer(doc="a.pdf", page=1, stated_value=10),
            suggested_action="Check",
        )

    # Valid with recomputed_value
    f_recomp = Finding(
        category=FindingCategory.CALCULATION_ERRORS,
        engine="boq",
        rule_id="BOQ-001",
        severity=Severity.CRITICAL,
        title="BOQ mismatch",
        description="qty * rate != amount",
        evidence_a=EvidencePointer(
            doc="boq.xlsx",
            page="BOQ",
            cell="D5",
            stated_value=1000,
            recomputed_value=1200,
        ),
        suggested_action="Fix formula",
        verified_rule=True,
        confidence=0.95,
    )
    assert f_recomp.severity == Severity.CRITICAL


def test_honesty_rule_and_low_confidence_gating() -> None:
    # Unverified rule cannot emit Critical
    f_unverified = Finding(
        category=FindingCategory.TECHNICAL_VIOLATIONS,
        engine="compliance",
        rule_id="IRC-TEST",
        severity=Severity.CRITICAL,
        title="Unverified rule test",
        description="Should downgrade",
        evidence_a=EvidencePointer(doc="dpr.pdf", page=1, stated_value=5),
        evidence_b=EvidencePointer(doc="rule.yaml", page=1, stated_value="TODO"),
        suggested_action="Verify rule",
        verified_rule=False,
        confidence=1.0,
    )
    assert f_unverified.severity == Severity.ADVISORY

    # Low confidence (<0.85) sets needs_human_check and cannot emit Critical
    f_low_conf = Finding(
        category=FindingCategory.CONFLICTING_INFORMATION,
        engine="reconciliation",
        rule_id="REC-002",
        severity=Severity.CRITICAL,
        title="Low confidence",
        description="Should downgrade and flag human check",
        evidence_a=EvidencePointer(doc="a.pdf", page=1, stated_value=10, confidence=0.70),
        evidence_b=EvidencePointer(doc="b.pdf", page=2, stated_value=12, confidence=0.99),
        suggested_action="Human check",
        verified_rule=True,
        confidence=0.95,
    )
    assert f_low_conf.needs_human_check is True
    assert f_low_conf.severity == Severity.ADVISORY


def test_ingest_all_four_file_types_and_store(tmp_path: Path) -> None:
    dpr_dir = tmp_path / "dpr"
    dpr_dir.mkdir()

    # 1. PDF with text page + blank scanned page
    pdf_path = dpr_dir / "report.pdf"
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Bill of Quantities Summary\nItem No 1 Qty 10 Rate 50 Amount 500")
    doc.new_page()  # blank / no text layer
    doc.save(str(pdf_path))
    doc.close()

    # 2. XLSX with formula and cached value
    xlsx_path = dpr_dir / "boq.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BOQ"
    ws["A1"] = "Item"
    ws["B1"] = "Qty"
    ws["C1"] = "Rate"
    ws["D1"] = "Amount"
    ws["A2"] = "Earthwork"
    ws["B2"] = 10
    ws["C2"] = 50
    ws["D2"] = "=B2*C2"
    wb.save(str(xlsx_path))
    wb.close()

    # 3. PPTX with slide text + notes
    pptx_path = dpr_dir / "briefing.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "NH-753B Alignment Overview"
    slide.notes_slide.notes_text_frame.text = "Speaker note: 4-lane highway"
    prs.save(str(pptx_path))

    # 4. DOCX
    docx_path = dpr_dir / "main.docx"
    word_doc = Document()
    word_doc.add_heading("Executive Summary", level=1)
    word_doc.add_paragraph("Project Length is 46.2 km along NH-753B in Gujarat.")
    word_doc.save(str(docx_path))

    res = ingest_folder(dpr_dir)
    assert not res.errors
    assert len(res.units) == 5  # 2 PDF pages + 1 XLSX sheet + 1 PPTX slide + 1 DOCX section

    # Blank PDF page must be flagged not_verified
    pdf_p2_cov = [c for c in res.coverage if c.doc == "report.pdf" and c.page == 2][0]
    assert "not_verified" in pdf_p2_cov.flags
    assert pdf_p2_cov.extraction_confidence == 0.0

    # XLSX dual-load should record formula
    xlsx_unit = [u for u in res.units if u.doc == "boq.xlsx"][0]
    assert xlsx_unit.page_type == PageType.BOQ
    d2 = [c for c in xlsx_unit.cells if c.cell == "D2"][0]
    assert d2.formula == "=B2*C2"

    # PPTX notes
    pptx_unit = [u for u in res.units if u.doc == "briefing.pptx"][0]
    assert "4-lane highway" in pptx_unit.notes

    # SQLite store roundtrip
    db_path = tmp_path / "audit.db"
    store = SQLiteStore(db_path)
    finding = Finding(
        category=FindingCategory.CALCULATION_ERRORS,
        engine="boq",
        rule_id="BOQ-001",
        severity=Severity.MAJOR,
        title="Test finding",
        description="Test desc",
        evidence_a=EvidencePointer(doc="boq.xlsx", page="BOQ", cell="D2", stated_value=500, recomputed_value=600),
        suggested_action="Fix",
        verified_rule=True,
    )
    summary = AuditSummary(
        project_folder=str(dpr_dir),
        total_units=len(res.units),
        findings=[finding],
        coverage=res.coverage,
    )
    fact = Fact(attribute="length_km", value=46.2, unit="km", doc="main.docx", page=1, raw_text="46.2 km")
    store.save_audit(summary, facts=[fact])

    loaded_findings = store.get_findings(summary.audit_id)
    assert len(loaded_findings) == 1
    assert loaded_findings[0].status == ReviewStatus.PENDING

    updated = store.update_finding_status(finding.id, ReviewStatus.REJECTED, "False positive due to rounding")
    assert updated is not None
    assert updated.status == ReviewStatus.REJECTED

    reg_cases = store.export_rejected_regression_cases(summary.audit_id)
    assert len(reg_cases) == 1
    assert reg_cases[0]["rejection_reason"] == "False positive due to rounding"
