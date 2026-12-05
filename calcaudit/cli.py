from __future__ import annotations

import argparse
from pathlib import Path

from calcaudit.pipeline import run_audit
from calcaudit.report.excel_exporter import export_excel_report
from calcaudit.report.json_exporter import export_json_reports
from calcaudit.report.pdf_exporter import export_pdf_report
from calcaudit.store.sqlite_store import SQLiteStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="calcaudit.cli",
        description="CalcAudit-DPR: Evidence-first auditor for highway Detailed Project Reports",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    audit_p = sub.add_parser("audit", help="Run an audit on a DPR project folder")
    audit_p.add_argument("folder", help="Path to DPR project folder")
    audit_p.add_argument("--out", default="outputs", help="Output directory for JSON/PDF/Excel reports")
    audit_p.add_argument("--db", default="calcaudit.db", help="SQLite database path")

    args = parser.parse_args(argv)

    if args.command == "audit":
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        summary, units, fact_store = run_audit(args.folder)

        store = SQLiteStore(args.db)
        store.save_audit(summary, facts=fact_store.facts)

        json_path, per_finding = export_json_reports(summary, out_dir)
        xlsx_path = export_excel_report(summary, out_dir / "audit_report.xlsx")
        pdf_path = export_pdf_report(summary, out_dir / "audit_report.pdf", units=units)

        print(f"Audit ID: {summary.audit_id}")
        print(f"Units ingested: {summary.total_units} (not verified: {summary.not_verified_units})")
        print(f"Findings emitted: {summary.total_findings}")
        print(f"JSON:  {json_path} (+ {len(per_finding)} per-finding files)")
        print(f"Excel: {xlsx_path}")
        print(f"PDF:   {pdf_path}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
