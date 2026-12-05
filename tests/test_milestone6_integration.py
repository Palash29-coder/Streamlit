from __future__ import annotations

import os
from pathlib import Path

import openpyxl
from fastapi.testclient import TestClient

from calcaudit.api.app import app
from calcaudit.cli import main as cli_main
from calcaudit.pipeline import run_audit
from calcaudit.report.excel_exporter import export_excel_report
from calcaudit.report.json_exporter import export_json_reports
from calcaudit.report.pdf_exporter import export_pdf_report

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "sample_dpr"


def test_integration_pipeline_exact_findings_and_exports(tmp_path: Path) -> None:
    summary, units, _ = run_audit(FIXTURE_DIR)

    rule_ids = {f.rule_id for f in summary.findings}
    expected_rules = {
        "CHN-001",                  # No chainage equation table
        "BOQ-LINE-ARITHMETIC",      # Subgrade 20*200 != 5000
        "XLS-ERROR-CELL",           # #REF! in boq.xlsx D4
        "XLS-HARDCODED-OVERRIDE",   # Hardcoded 5000 in formula column D
        "XLS-INCONSISTENT-FORMULA", # SUM(D2:D5) in formula column D
        "REC-LANE_CONFIGURATION",   # 4-lane vs 2-lane
        "INT-FOREIGN-HIGHWAY",      # NH-48 vs NH-753B
        "INT-FOREIGN-PIU",          # PIU Surat vs PIU Bharuch
    }
    assert rule_ids == expected_rules

    # Every finding must have 2 pointers or 1 pointer + recomputed_value
    for f in summary.findings:
        assert f.evidence_b is not None or f.evidence_a.recomputed_value is not None

    # Export JSON, Excel, PDF
    json_path, per_finding = export_json_reports(summary, tmp_path / "out")
    assert json_path.exists()
    assert len(per_finding) == len(summary.findings)

    xlsx_path = export_excel_report(summary, tmp_path / "out" / "audit_report.xlsx")
    assert xlsx_path.exists()
    wb = openpyxl.load_workbook(str(xlsx_path))
    assert set(wb.sheetnames) == {"Findings", "Coverage Log", "Rule List"}
    wb.close()

    pdf_path = export_pdf_report(summary, tmp_path / "out" / "audit_report.pdf", units=units)
    assert pdf_path.exists()
    assert pdf_path.stat().st_size > 1000


def test_cli_and_fastapi_endpoints(tmp_path: Path) -> None:
    out_dir = tmp_path / "cli_out"
    db_path = tmp_path / "cli.db"

    rc = cli_main(["audit", str(FIXTURE_DIR), "--out", str(out_dir), "--db", str(db_path)])
    assert rc == 0
    assert (out_dir / "audit_report.json").exists()
    assert (out_dir / "audit_report.xlsx").exists()
    assert (out_dir / "audit_report.pdf").exists()

    os.environ["CALCAUDIT_DB"] = str(tmp_path / "api.db")
    client = TestClient(app)
    assert client.get("/health").status_code == 200

    res = client.post("/audit", json={"folder": str(FIXTURE_DIR)})
    assert res.status_code == 200
    audit_id = res.json()["audit_id"]

    f_res = client.get(f"/audits/{audit_id}/findings")
    assert f_res.status_code == 200
    findings = f_res.json()
    assert len(findings) == 9

    first_id = findings[0]["id"]
    patch_res = client.patch(
        f"/findings/{first_id}",
        json={"status": "Accepted", "reviewer_note": "Confirmed defect"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "Accepted"
