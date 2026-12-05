from __future__ import annotations

from pathlib import Path

from calcaudit.models import AuditSummary


def export_json_reports(summary: AuditSummary, output_dir: str | Path) -> tuple[Path, list[Path]]:
    """Export full audit JSON and one JSON file per finding."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    findings_dir = out / "findings"
    findings_dir.mkdir(parents=True, exist_ok=True)

    full_path = out / "audit_report.json"
    full_path.write_text(summary.model_dump_json(indent=2), encoding="utf-8")

    per_finding: list[Path] = []
    for fnd in summary.findings:
        fpath = findings_dir / f"{fnd.id}.json"
        fpath.write_text(fnd.model_dump_json(indent=2), encoding="utf-8")
        per_finding.append(fpath)

    return full_path, per_finding
