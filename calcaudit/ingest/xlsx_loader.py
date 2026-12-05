from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl

from calcaudit.ingest.classifier import classify_unit
from calcaudit.models import (
    CellRecord,
    CoverageRecord,
    DocumentUnit,
    ExtractedTable,
    OCRStatus,
)


def load_xlsx(file_path: Path) -> list[DocumentUnit]:
    """Load an XLSX workbook twice (formulas + cached values) per sheet."""
    doc_name = file_path.name
    wb_formulas = openpyxl.load_workbook(str(file_path), data_only=False)
    wb_values = openpyxl.load_workbook(str(file_path), data_only=True)
    units: list[DocumentUnit] = []

    try:
        for sheet_name in wb_formulas.sheetnames:
            ws_f = wb_formulas[sheet_name]
            ws_v = wb_values[sheet_name]

            cells: list[CellRecord] = []
            text_lines: list[str] = []
            table_rows: list[list[str]] = []

            max_row = ws_f.max_row or 0
            max_col = ws_f.max_column or 0

            for r in range(1, max_row + 1):
                row_vals: list[str] = []
                row_non_empty = False
                for c in range(1, max_col + 1):
                    cell_f = ws_f.cell(row=r, column=c)
                    cell_v = ws_v.cell(row=r, column=c)
                    raw_f = cell_f.value
                    raw_v = cell_v.value
                    coord = cell_f.coordinate

                    formula: str | None = None
                    cached_val: Any = raw_v
                    if isinstance(raw_f, str) and raw_f.startswith("="):
                        formula = raw_f
                    elif raw_v is None and raw_f is not None:
                        cached_val = raw_f

                    if raw_f is not None or raw_v is not None:
                        row_non_empty = True
                        cells.append(
                            CellRecord(
                                sheet=sheet_name,
                                cell=coord,
                                row=r,
                                col=c,
                                formula=formula,
                                cached_value=cached_val,
                                data_type=cell_f.data_type,
                            )
                        )
                    display = "" if cached_val is None else str(cached_val)
                    row_vals.append(display)

                if row_non_empty:
                    table_rows.append(row_vals)
                    text_lines.append(" | ".join(v for v in row_vals if v))

            text = "\n".join(text_lines)
            tables: list[ExtractedTable] = []
            if table_rows:
                tables.append(
                    ExtractedTable(
                        doc=doc_name,
                        page=sheet_name,
                        headers=table_rows[0],
                        rows=table_rows[1:],
                    )
                )

            flags: list[str] = []
            confidence = 1.0
            if not cells:
                flags.append("empty_sheet")

            page_type = classify_unit(
                text, tables=tables, sheet_name=sheet_name, file_type="xlsx"
            )
            coverage = CoverageRecord(
                doc=doc_name,
                page=sheet_name,
                type=page_type,
                engines_run=["ingest.xlsx"],
                extraction_confidence=confidence,
                ocr_status=OCRStatus.NOT_NEEDED,
                flags=flags,
            )
            units.append(
                DocumentUnit(
                    doc=doc_name,
                    file_path=str(file_path),
                    file_type="xlsx",
                    page=sheet_name,
                    page_type=page_type,
                    text=text,
                    tables=tables,
                    cells=cells,
                    coverage=coverage,
                )
            )
    finally:
        wb_formulas.close()
        wb_values.close()

    return units
