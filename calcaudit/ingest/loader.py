from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from calcaudit.extract.ocr_adapter import OCRAdapter
from calcaudit.ingest.docx_loader import load_docx
from calcaudit.ingest.pdf_loader import load_pdf
from calcaudit.ingest.pptx_loader import load_pptx
from calcaudit.ingest.xlsx_loader import load_xlsx
from calcaudit.models import CoverageRecord, DocumentUnit, OCRStatus, PageType

SUPPORTED_EXTENSIONS = {".pdf", ".xlsx", ".pptx", ".docx"}


@dataclass
class IngestResult:
    folder: str
    units: list[DocumentUnit] = field(default_factory=list)
    coverage: list[CoverageRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def ingest_folder(
    folder_path: str | Path,
    ocr_adapter: OCRAdapter | None = None,
) -> IngestResult:
    """Ingest all supported DPR files (PDF, XLSX, PPTX, DOCX) in a folder."""
    root = Path(folder_path)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"DPR folder does not exist: {folder_path}")

    result = IngestResult(folder=str(root))
    files = sorted(
        p for p in root.rglob("*")
        if p.is_file()
        and p.suffix.lower() in SUPPORTED_EXTENSIONS
        and not p.name.startswith("~$")
    )

    for fpath in files:
        ext = fpath.suffix.lower()
        try:
            if ext == ".pdf":
                loaded = load_pdf(fpath, ocr_adapter=ocr_adapter)
            elif ext == ".xlsx":
                loaded = load_xlsx(fpath)
            elif ext == ".pptx":
                loaded = load_pptx(fpath)
            elif ext == ".docx":
                loaded = load_docx(fpath)
            else:
                continue
            result.units.extend(loaded)
            result.coverage.extend(u.coverage for u in loaded)
        except Exception as exc:
            err_msg = f"Failed to ingest {fpath.name}: {exc}"
            result.errors.append(err_msg)
            cov = CoverageRecord(
                doc=fpath.name,
                page=1,
                type=PageType.UNKNOWN,
                engines_run=[],
                extraction_confidence=0.0,
                ocr_status=OCRStatus.FAILED,
                flags=["not_verified", "ingestion_error"],
            )
            result.coverage.append(cov)

    return result
