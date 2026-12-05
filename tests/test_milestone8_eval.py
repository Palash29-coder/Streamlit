from __future__ import annotations

from pathlib import Path

import openpyxl
import pymupdf

from calcaudit.eval.runner import run_evaluation


def test_error_injection_eval_harness_and_baselines(tmp_path: Path) -> None:
    clean_dir = tmp_path / "clean_dpr"
    clean_dir.mkdir()

    # Clean PDF
    pdf = pymupdf.open()
    p1 = pdf.new_page()
    p1.insert_text(
        (72, 72),
        (
            "Executive Summary NH-753B\n"
            "Project Length is 46.2 km. Configuration is 4-lane.\n"
            "Traffic Survey AADT and Pavement Design CBR 8% MSA 30.\n"
            "Alignment Existing Chainage and Design Chainage.\n"
        ),
    )
    pdf.save(str(clean_dir / "clean_main.pdf"))
    pdf.close()

    # Clean XLSX BOQ
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BOQ"
    ws.append(["Bill of Quantities - Item", "Qty", "Rate", "Amount"])
    ws.append(["Earthwork", 10, 100, "=B2*C2"])
    ws.append(["PCC", 20, 200, "=B3*C3"])
    ws.append(["RCC", 10, 300, "=B4*C4"])
    wb.save(str(clean_dir / "clean_boq.xlsx"))
    wb.close()

    metrics, md, csv_path, manifest = run_evaluation(clean_dir, tmp_path / "eval_out", seed=123)
    assert len(manifest) == 4
    assert (tmp_path / "eval_out" / "perturbed" / "ground_truth_manifest.json").exists()
    assert (tmp_path / "eval_out" / "eval_metrics.md").exists()
    assert csv_path.exists()

    # Auditor should catch all 4 injected defects
    assert metrics.micro_recall == 1.0
    assert metrics.page_localisation_accuracy == 1.0
    assert "**Micro Average**" in md
    assert "**Macro Average**" in md
    assert "SKIPPED" in md
