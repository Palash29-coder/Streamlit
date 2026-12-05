from __future__ import annotations

import json
import random
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

import openpyxl
import pymupdf

from calcaudit.models import FindingCategory


@dataclass
class InjectedDefect:
    defect_id: str
    category: str
    doc: str
    page: str
    description: str


def inject_errors(
    clean_dir: str | Path,
    out_dir: str | Path,
    seed: int = 42,
) -> tuple[Path, list[InjectedDefect]]:
    """Copy a clean DPR folder and apply seeded, logged perturbations across categories."""
    rng = random.Random(seed)
    src = Path(clean_dir)
    dst = Path(out_dir)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)

    manifest: list[InjectedDefect] = []

    # 1. Perturb XLSX BOQ: break a formula with #REF! and break a line-item amount
    xlsx_files = sorted(dst.glob("*.xlsx"))
    if xlsx_files:
        xf = xlsx_files[0]
        wb = openpyxl.load_workbook(str(xf))
        ws = wb.active
        sheet_name = ws.title
        # Find a numeric/formula cell in column D (row >= 2)
        target_row = 2 if ws.max_row >= 2 else None
        if target_row is not None:
            ws.cell(row=target_row, column=4, value="=#REF!*100")
            manifest.append(
                InjectedDefect(
                    defect_id="DEF-XLS-REF",
                    category=FindingCategory.CALCULATION_ERRORS.value,
                    doc=xf.name,
                    page=sheet_name,
                    description=f"Injected #REF! error in {xf.name} {sheet_name}!D{target_row}",
                )
            )
        if ws.max_row >= 3:
            ws.cell(row=3, column=4, value=rng.randint(90000, 99999))
            manifest.append(
                InjectedDefect(
                    defect_id="DEF-BOQ-AMT",
                    category=FindingCategory.CALCULATION_ERRORS.value,
                    doc=xf.name,
                    page=sheet_name,
                    description=f"Injected broken BOQ amount in {xf.name} {sheet_name}!D3",
                )
            )
        wb.save(str(xf))
        wb.close()

    # 2. Perturb PDF: inject conflicting lane configuration + foreign highway identifier
    pdf_files = sorted(dst.glob("*.pdf"))
    if pdf_files:
        pf = pdf_files[0]
        doc = pymupdf.open(str(pf))
        new_page = doc.new_page()
        p_num = len(doc)
        new_page.insert_text(
            (72, 72),
            "Addendum Note: Configuration is 6-lane. Copied from NH-99 corridor.",
        )
        doc.save(str(pf), incremental=False) if False else doc.save(str(pf) + ".tmp")
        doc.close()
        shutil.move(str(pf) + ".tmp", str(pf))
        manifest.append(
            InjectedDefect(
                defect_id="DEF-CONF-LANE",
                category=FindingCategory.CONFLICTING_INFORMATION.value,
                doc=pf.name,
                page=str(p_num),
                description="Injected conflicting 6-lane configuration",
            )
        )
        manifest.append(
            InjectedDefect(
                defect_id="DEF-INT-HW",
                category=FindingCategory.INTEGRITY_CONTAMINATION.value,
                doc=pf.name,
                page=str(p_num),
                description="Injected foreign highway identifier NH-99",
            )
        )

    manifest_path = dst / "ground_truth_manifest.json"
    manifest_path.write_text(
        json.dumps([asdict(d) for d in manifest], indent=2),
        encoding="utf-8",
    )
    return dst, manifest
