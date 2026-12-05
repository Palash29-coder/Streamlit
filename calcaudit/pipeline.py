from __future__ import annotations

from collections import Counter
from pathlib import Path

from calcaudit.engines.calculation.boq import audit_boq_units
from calcaudit.engines.calculation.rates import audit_rate_outliers
from calcaudit.engines.calculation.workbook_graph import audit_workbook_graph
from calcaudit.engines.completeness import audit_completeness
from calcaudit.engines.compliance import audit_compliance
from calcaudit.engines.integrity import audit_integrity
from calcaudit.engines.reconciliation import audit_reconciliation
from calcaudit.engines.triage import triage_findings
from calcaudit.extract.ocr_adapter import OCRAdapter
from calcaudit.graph.chainage import extract_chainage_equation_table
from calcaudit.graph.fact_store import FactStore
from calcaudit.ingest.loader import ingest_folder
from calcaudit.models import AuditSummary, DocumentUnit, Finding


def run_audit(
    project_folder: str | Path,
    ocr_adapter: OCRAdapter | None = None,
    rules_dir: str | Path | None = None,
) -> tuple[AuditSummary, list[DocumentUnit], FactStore]:
    """Execute the full CalcAudit-DPR pipeline on a folder of DPR files."""
    ingest_res = ingest_folder(project_folder, ocr_adapter=ocr_adapter)
    units = ingest_res.units

    fact_store = FactStore()
    fact_store.ingest_units(units)

    raw_findings: list[Finding] = []

    # 1. Chainage equation check
    _, align_note = extract_chainage_equation_table(units)
    if align_note is not None:
        raw_findings.append(align_note)

    # 2. Calculation engines
    raw_findings.extend(audit_boq_units(units))
    raw_findings.extend(audit_workbook_graph(units))
    raw_findings.extend(audit_rate_outliers(units))

    # 3. Reconciliation, Completeness, Integrity
    raw_findings.extend(audit_reconciliation(fact_store))
    raw_findings.extend(audit_completeness(units, fact_store))
    raw_findings.extend(audit_integrity(units))

    # 4. Compliance rules
    comp_findings, rule_log = audit_compliance(fact_store, rules_dir=rules_dir)
    raw_findings.extend(comp_findings)

    # 5. Triage & Deduplication
    final_findings = triage_findings(raw_findings)

    # Update coverage records with engines run
    engines_list = [
        "chainage",
        "calculation.boq",
        "calculation.workbook_graph",
        "calculation.rates",
        "reconciliation",
        "completeness",
        "integrity",
        "compliance",
    ]
    for cov in ingest_res.coverage:
        for eng in engines_list:
            if eng not in cov.engines_run:
                cov.engines_run.append(eng)

    by_cat = Counter(f.category.value for f in final_findings)
    by_sev = Counter(f.severity.value for f in final_findings)
    not_verified_cnt = sum(1 for c in ingest_res.coverage if "not_verified" in c.flags)

    summary = AuditSummary(
        project_folder=str(Path(project_folder).resolve()),
        total_units=len(units),
        not_verified_units=not_verified_cnt,
        total_facts=len(fact_store.facts),
        total_entities=len(fact_store.entities),
        total_findings=len(final_findings),
        findings_by_category=dict(by_cat),
        findings_by_severity=dict(by_sev),
        findings=final_findings,
        coverage=ingest_res.coverage,
        entities=fact_store.entities,
        rules_evaluated=rule_log,
    )
    return summary, units, fact_store
