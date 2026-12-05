from __future__ import annotations

from pathlib import Path
from typing import Any

import pdfplumber
import pymupdf

from calcaudit.extract.ocr_adapter import LocalStubOCRAdapter, OCRAdapter
from calcaudit.ingest.classifier import classify_unit
from calcaudit.models import (
    CoverageRecord,
    DocumentUnit,
    ExtractedTable,
    OCRStatus,
    PageType,
)


def load_pdf(
    file_path: Path,
    ocr_adapter: OCRAdapter | None = None,
) -> list[DocumentUnit]:
    """Load a PDF file page-by-page using PyMuPDF and pdfplumber.

    If a page has no text layer, runs OCR through the pluggable local backend
    and records ocr_status and 'not_verified' flags when OCR cannot verify it.
    """
    ocr = ocr_adapter or LocalStubOCRAdapter()
    doc_name = file_path.name
    units: list[DocumentUnit] = []

    fitz_doc = pymupdf.open(str(file_path))
    plumber_doc = pdfplumber.open(str(file_path))

    try:
        for page_idx in range(len(fitz_doc)):
            page_num = page_idx + 1
            fitz_page = fitz_doc[page_idx]
            plumber_page = plumber_doc.pages[page_idx]

            text = fitz_page.get_text("text") or ""
            word_boxes: list[dict[str, Any]] = []
            for w in fitz_page.get_text("words"):
                # w = (x0, y0, x1, y1, word, block_no, line_no, word_no)
                word_boxes.append(
                    {
                        "x0": float(w[0]),
                        "y0": float(w[1]),
                        "x1": float(w[2]),
                        "y1": float(w[3]),
                        "text": str(w[4]),
                    }
                )

            tables: list[ExtractedTable] = []
            try:
                raw_tables = plumber_page.extract_tables() or []
                for tbl in raw_tables:
                    cleaned = [
                        [(cell or "").strip() for cell in row]
                        for row in tbl
                        if row and any((c or "").strip() for c in row)
                    ]
                    if cleaned:
                        headers = cleaned[0]
                        rows = cleaned[1:] if len(cleaned) > 1 else []
                        tables.append(
                            ExtractedTable(
                                doc=doc_name,
                                page=page_num,
                                headers=headers,
                                rows=rows,
                            )
                        )
            except Exception:
                pass

            ocr_status = OCRStatus.NOT_NEEDED
            flags: list[str] = []
            confidence = 1.0

            if len(text.strip()) < 20 and not tables:
                # No text layer detected — attempt OCR
                try:
                    pix = fitz_page.get_pixmap(dpi=150)
                    ocr_res = ocr.ocr_image_bytes(pix.tobytes("png"))
                    ocr_status = ocr_res.status
                    if ocr_res.status == OCRStatus.COMPLETED and ocr_res.text.strip():
                        text = ocr_res.text
                        confidence = ocr_res.confidence
                        if confidence < 0.85:
                            flags.append("low_ocr_confidence")
                    else:
                        confidence = 0.0
                        flags.append("not_verified")
                        flags.append("no_text_layer")
                except Exception:
                    ocr_status = OCRStatus.FAILED
                    confidence = 0.0
                    flags.append("not_verified")
                    flags.append("ocr_failed")

            page_type = classify_unit(text, tables=tables, file_type="pdf")
            coverage = CoverageRecord(
                doc=doc_name,
                page=page_num,
                type=page_type,
                engines_run=["ingest.pdf"],
                extraction_confidence=confidence,
                ocr_status=ocr_status,
                flags=flags,
            )
            units.append(
                DocumentUnit(
                    doc=doc_name,
                    file_path=str(file_path),
                    file_type="pdf",
                    page=page_num,
                    page_type=page_type,
                    text=text,
                    tables=tables,
                    word_boxes=word_boxes,
                    coverage=coverage,
                )
            )
    finally:
        fitz_doc.close()
        plumber_doc.close()

    return units
