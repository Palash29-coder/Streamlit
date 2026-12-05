from __future__ import annotations

from pathlib import Path

from docx import Document

from calcaudit.ingest.classifier import classify_unit
from calcaudit.models import (
    CoverageRecord,
    DocumentUnit,
    ExtractedTable,
    OCRStatus,
)


def load_docx(file_path: Path) -> list[DocumentUnit]:
    """Load a DOCX file, splitting into logical sections by Heading 1 or single unit."""
    doc_name = file_path.name
    document = Document(str(file_path))

    # Collect headers/footers
    header_footer_lines: list[str] = []
    for section in document.sections:
        for hf in (section.header, section.footer):
            if hf:
                for p in hf.paragraphs:
                    if p.text.strip():
                        header_footer_lines.append(p.text.strip())

    # Group paragraphs into sections on Heading 1 boundaries
    sections_text: list[list[str]] = [[]]
    for p in document.paragraphs:
        txt = p.text.strip()
        if not txt:
            continue
        style_name = (p.style.name or "").lower() if p.style else ""
        if "heading 1" in style_name and sections_text[-1]:
            sections_text.append([txt])
        else:
            sections_text[-1].append(txt)

    if header_footer_lines and sections_text:
        sections_text[0] = header_footer_lines + sections_text[0]

    # Extract tables and attach to first section (or distribute)
    all_tables: list[ExtractedTable] = []
    for tbl in document.tables:
        rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
        if rows:
            all_tables.append(
                ExtractedTable(
                    doc=doc_name,
                    page=1,
                    headers=rows[0],
                    rows=rows[1:],
                )
            )

    units: list[DocumentUnit] = []
    for idx, para_list in enumerate(sections_text, start=1):
        text = "\n".join(para_list)
        unit_tables = all_tables if idx == 1 else []
        flags: list[str] = []
        confidence = 1.0
        if not text and not unit_tables:
            flags.append("not_verified")
            confidence = 0.0

        page_type = classify_unit(text, tables=unit_tables, file_type="docx")
        coverage = CoverageRecord(
            doc=doc_name,
            page=idx,
            type=page_type,
            engines_run=["ingest.docx"],
            extraction_confidence=confidence,
            ocr_status=OCRStatus.NOT_NEEDED,
            flags=flags,
        )
        units.append(
            DocumentUnit(
                doc=doc_name,
                file_path=str(file_path),
                file_type="docx",
                page=idx,
                page_type=page_type,
                text=text,
                tables=unit_tables,
                coverage=coverage,
            )
        )

    return units
