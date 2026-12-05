from __future__ import annotations

import io
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from calcaudit.models import AuditSummary, DocumentUnit


def crop_highlighted_pdf_region(
    pdf_path: str | Path,
    page_num: int,
    bbox: list[float],
    dpi: int = 150,
    pad_pts: float = 24.0,
) -> io.BytesIO | None:
    """Render a PDF page region around bbox with a red highlight box and return PNG BytesIO."""
    try:
        doc = pymupdf.open(str(pdf_path))
        if page_num < 1 or page_num > len(doc):
            doc.close()
            return None
        page = doc[page_num - 1]
        rect = page.rect
        x0, y0, x1, y1 = bbox
        clip = pymupdf.Rect(
            max(rect.x0, x0 - pad_pts),
            max(rect.y0, y0 - pad_pts),
            min(rect.x1, x1 + pad_pts),
            min(rect.y1, y1 + pad_pts),
        )
        zoom = dpi / 72.0
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip)
        img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGBA")
        draw = ImageDraw.Draw(img)
        hx0 = (x0 - clip.x0) * zoom
        hy0 = (y0 - clip.y0) * zoom
        hx1 = (x1 - clip.x0) * zoom
        hy1 = (y1 - clip.y0) * zoom
        draw.rectangle([hx0, hy0, hx1, hy1], outline=(220, 38, 38, 255), width=3)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        doc.close()
        return buf
    except Exception:
        return None


def export_pdf_report(
    summary: AuditSummary,
    output_path: str | Path,
    units: list[DocumentUnit] | None = None,
) -> Path:
    """Export PDF audit report with executive summary, coverage log, and highlighted evidence crops."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    doc_paths: dict[str, str] = {}
    if units:
        for u in units:
            doc_paths[u.doc] = u.file_path

    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph("CalcAudit-DPR Audit Report", styles["Title"]))
    story.append(Paragraph(f"Project Folder: {summary.project_folder}", styles["Normal"]))
    story.append(
        Paragraph(
            f"Audit ID: {summary.audit_id} | Units: {summary.total_units} | "
            f"Not Verified Units: {summary.not_verified_units} | "
            f"Total Findings: {summary.total_findings}",
            styles["Normal"],
        )
    )
    story.append(Spacer(1, 12))

    # Coverage summary table
    story.append(Paragraph("Coverage Log Summary", styles["Heading2"]))
    cov_rows = [["Document", "Unit", "Type", "Confidence", "OCR", "Flags"]]
    for cov in summary.coverage[:50]:
        cov_rows.append(
            [
                cov.doc[:28],
                str(cov.page),
                cov.type.value,
                f"{cov.extraction_confidence:.2f}",
                cov.ocr_status.value,
                ", ".join(cov.flags) or "-",
            ]
        )
    t_cov = Table(cov_rows, repeatRows=1)
    t_cov.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E78")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ]
        )
    )
    story.append(t_cov)
    story.append(Spacer(1, 14))

    # Findings section
    story.append(Paragraph("Audit Findings", styles["Heading2"]))
    for f in summary.findings:
        badge = f"[{f.severity.value}] [{f.category.value}] {f.title}"
        story.append(Paragraph(badge, styles["Heading3"]))
        story.append(
            Paragraph(
                f"<b>Rule:</b> {f.rule_id} (verified={f.verified_rule}) | "
                f"<b>Engine:</b> {f.engine} | <b>Confidence:</b> {f.confidence:.2f} | "
                f"<b>Priority:</b> {f.priority_score:.2f}",
                styles["Normal"],
            )
        )
        story.append(Paragraph(f.description, styles["Normal"]))
        story.append(
            Paragraph(
                f"<b>Evidence A:</b> {f.evidence_a.doc} p.{f.evidence_a.page} "
                f"{f.evidence_a.cell or ''} — stated={f.evidence_a.stated_value}"
                + (
                    f", recomputed={f.evidence_a.recomputed_value}"
                    if f.evidence_a.recomputed_value is not None
                    else ""
                ),
                styles["Normal"],
            )
        )
        if f.evidence_b:
            story.append(
                Paragraph(
                    f"<b>Evidence B:</b> {f.evidence_b.doc} p.{f.evidence_b.page} "
                    f"{f.evidence_b.cell or ''} — stated={f.evidence_b.stated_value}",
                    styles["Normal"],
                )
            )
        story.append(Paragraph(f"<b>Suggested Action:</b> {f.suggested_action}", styles["Normal"]))

        # Embed cropped highlighted source image if bbox exists on a PDF pointer
        for ptr in (f.evidence_a, f.evidence_b):
            if ptr and ptr.bbox and isinstance(ptr.page, int) and ptr.doc in doc_paths:
                if doc_paths[ptr.doc].lower().endswith(".pdf"):
                    img_buf = crop_highlighted_pdf_region(doc_paths[ptr.doc], ptr.page, ptr.bbox)
                    if img_buf is not None:
                        story.append(Spacer(1, 4))
                        story.append(RLImage(img_buf, width=360, height=90, kind="proportional"))
                        break

        story.append(Spacer(1, 10))

    pdf_doc = SimpleDocTemplate(str(out), pagesize=A4)
    pdf_doc.build(story)
    return out
