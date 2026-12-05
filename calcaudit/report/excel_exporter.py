from __future__ import annotations

from pathlib import Path

import openpyxl
from openpyxl.styles import Font, PatternFill

from calcaudit.models import AuditSummary


def export_excel_report(summary: AuditSummary, output_path: str | Path) -> Path:
    """Export findings, coverage log, and rule list (with verified status) to Excel."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    # Sheet 1: Findings
    ws_f = wb.active
    ws_f.title = "Findings"
    f_headers = [
        "ID",
        "Category",
        "Engine",
        "Rule ID",
        "Severity",
        "Verified Rule",
        "Needs Human Check",
        "Priority Score",
        "Title",
        "Description",
        "Evidence A",
        "Evidence B / Recomputed",
        "Suggested Action",
        "Status",
        "Reviewer Note",
    ]
    ws_f.append(f_headers)
    for cell in ws_f[1]:
        cell.fill = header_fill
        cell.font = header_font

    for f in summary.findings:
        ev_a = f"{f.evidence_a.doc} p.{f.evidence_a.page} {f.evidence_a.cell or ''} | stated={f.evidence_a.stated_value}"
        if f.evidence_b:
            ev_b = f"{f.evidence_b.doc} p.{f.evidence_b.page} {f.evidence_b.cell or ''} | stated={f.evidence_b.stated_value}"
        else:
            ev_b = f"recomputed={f.evidence_a.recomputed_value}"
        ws_f.append(
            [
                f.id,
                f.category.value,
                f.engine,
                f.rule_id,
                f.severity.value,
                f.verified_rule,
                f.needs_human_check,
                f.priority_score,
                f.title,
                f.description,
                ev_a,
                ev_b,
                f.suggested_action,
                f.status.value,
                f.reviewer_note or "",
            ]
        )

    # Sheet 2: Coverage Log
    ws_c = wb.create_sheet("Coverage Log")
    c_headers = ["Doc", "Page/Slide/Sheet", "Type", "Confidence", "OCR Status", "Flags", "Engines Run"]
    ws_c.append(c_headers)
    for cell in ws_c[1]:
        cell.fill = header_fill
        cell.font = header_font

    for cov in summary.coverage:
        ws_c.append(
            [
                cov.doc,
                str(cov.page),
                cov.type.value,
                cov.extraction_confidence,
                cov.ocr_status.value,
                ", ".join(cov.flags),
                ", ".join(cov.engines_run),
            ]
        )

    # Sheet 3: Rule List
    ws_r = wb.create_sheet("Rule List")
    r_headers = ["Rule ID", "Clause", "Verified", "Evaluation Status"]
    ws_r.append(r_headers)
    for cell in ws_r[1]:
        cell.fill = header_fill
        cell.font = header_font

    for r in summary.rules_evaluated:
        ws_r.append(
            [
                r.get("rule_id", ""),
                r.get("clause", ""),
                bool(r.get("verified", False)),
                r.get("status", ""),
            ]
        )

    wb.save(str(out))
    wb.close()
    return out
