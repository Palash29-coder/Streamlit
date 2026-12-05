from __future__ import annotations

from pathlib import Path

from pptx import Presentation

from calcaudit.ingest.classifier import classify_unit
from calcaudit.models import (
    CoverageRecord,
    DocumentUnit,
    ExtractedTable,
    OCRStatus,
)


def load_pptx(file_path: Path) -> list[DocumentUnit]:
    """Load a PPTX presentation slide-by-slide (shapes, tables, speaker notes)."""
    doc_name = file_path.name
    prs = Presentation(str(file_path))
    units: list[DocumentUnit] = []

    for idx, slide in enumerate(prs.slides, start=1):
        text_parts: list[str] = []
        tables: list[ExtractedTable] = []

        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    text_parts.append(txt)
            if shape.has_table:
                tbl_rows: list[list[str]] = []
                for row in shape.table.rows:
                    tbl_rows.append([cell.text.strip() for cell in row.cells])
                if tbl_rows:
                    tables.append(
                        ExtractedTable(
                            doc=doc_name,
                            page=idx,
                            headers=tbl_rows[0],
                            rows=tbl_rows[1:],
                        )
                    )

        notes = ""
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()

        full_text = "\n".join(text_parts)
        flags: list[str] = []
        confidence = 1.0
        if not full_text and not tables and not notes:
            flags.append("not_verified")
            confidence = 0.0

        page_type = classify_unit(full_text, tables=tables, file_type="pptx")
        coverage = CoverageRecord(
            doc=doc_name,
            page=idx,
            type=page_type,
            engines_run=["ingest.pptx"],
            extraction_confidence=confidence,
            ocr_status=OCRStatus.NOT_NEEDED,
            flags=flags,
        )
        units.append(
            DocumentUnit(
                doc=doc_name,
                file_path=str(file_path),
                file_type="pptx",
                page=idx,
                page_type=page_type,
                text=full_text,
                tables=tables,
                notes=notes,
                coverage=coverage,
            )
        )

    return units
