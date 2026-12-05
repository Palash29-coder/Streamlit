from __future__ import annotations

from calcaudit.engines.completeness import audit_completeness
from calcaudit.engines.integrity import audit_integrity
from calcaudit.engines.reconciliation import audit_reconciliation
from calcaudit.graph.fact_store import FactStore
from calcaudit.models import (
    CoverageRecord,
    DocumentUnit,
    ExtractedTable,
    Fact,
    PageType,
    Severity,
)


def test_reconciliation_unit_normalization_and_tolerances() -> None:
    store = FactStore()
    # 46.2 km vs 46200 m -> equal after unit normalization -> NO conflict
    store.add_fact(
        Fact(entity_id="proj_1", attribute="project_length", value=46.2, unit="km", doc="a.pdf", page=1, raw_text="46.2 km")
    )
    store.add_fact(
        Fact(entity_id="proj_1", attribute="project_length", value=46200.0, unit="m", doc="b.pdf", page=2, raw_text="46200 m")
    )

    # 4-lane vs 2-lane -> exact tolerance 0 -> Critical conflict
    store.add_fact(
        Fact(entity_id="proj_1", attribute="lane_configuration", value=4, unit="lanes", doc="a.pdf", page=1, raw_text="4-lane")
    )
    store.add_fact(
        Fact(entity_id="proj_1", attribute="lane_configuration", value=2, unit="lanes", doc="c.pptx", page=3, raw_text="2-lane")
    )

    findings = audit_reconciliation(store)
    assert len(findings) == 1
    assert findings[0].rule_id == "REC-LANE_CONFIGURATION"
    assert findings[0].severity == Severity.CRITICAL


def test_completeness_missing_section_and_bidirectional_orphans() -> None:
    u_sched = DocumentUnit(
        doc="dpr.pdf",
        file_path="dpr.pdf",
        file_type="pdf",
        page=1,
        page_type=PageType.TABLE,
        text="Executive Summary and Traffic Survey AADT",
        tables=[
            ExtractedTable(
                doc="dpr.pdf",
                page=1,
                headers=["Structure", "Chainage"],
                rows=[["Major Bridge", "10+500"], ["Minor Bridge", "12+000"]],
            )
        ],
        coverage=CoverageRecord(doc="dpr.pdf", page=1, type=PageType.TABLE),
    )
    u_drg = DocumentUnit(
        doc="drawings.pdf",
        file_path="drawings.pdf",
        file_type="pdf",
        page=1,
        page_type=PageType.DRAWING,
        text="Drawing List",
        tables=[
            ExtractedTable(
                doc="drawings.pdf",
                page=1,
                headers=["Drawing No", "Chainage"],
                rows=[["GAD-1", "10+500"], ["GAD-99", "15+000"]],
            )
        ],
        coverage=CoverageRecord(doc="drawings.pdf", page=1, type=PageType.DRAWING),
    )
    store = FactStore()
    store.ingest_units([u_sched, u_drg])
    findings = audit_completeness([u_sched, u_drg], store)
    rules = {f.rule_id for f in findings}
    # Missing Pavement Design & BOQ sections
    assert "SEC-PAVEMENT" in rules
    assert "SEC-BOQ" in rules
    # Bidirectional orphans: 15+000 in drawing not schedule; 12+000 in schedule not drawing
    assert "ORPHAN-DRG-VS-SCHED" in rules
    assert "ORPHAN-SCHED-VS-DRG" in rules


def test_integrity_foreign_highway_and_piu() -> None:
    u1 = DocumentUnit(
        doc="main.pdf",
        file_path="main.pdf",
        file_type="pdf",
        page=1,
        text="Project DPR for NH-753B under PIU Bharuch.",
        coverage=CoverageRecord(doc="main.pdf", page=1),
    )
    u2 = DocumentUnit(
        doc="main.pdf",
        file_path="main.pdf",
        file_type="pdf",
        page=2,
        text="Salient features of NH-753B corridor under PIU Bharuch.",
        coverage=CoverageRecord(doc="main.pdf", page=2),
    )
    u3 = DocumentUnit(
        doc="pave.pdf",
        file_path="pave.pdf",
        file_type="pdf",
        page=5,
        text="Design check copied from NH-48 project under PIU Surat.",
        coverage=CoverageRecord(doc="pave.pdf", page=5),
    )
    findings = audit_integrity([u1, u2, u3])
    rules = {f.rule_id for f in findings}
    assert "INT-FOREIGN-HIGHWAY" in rules
    assert "INT-FOREIGN-PIU" in rules
