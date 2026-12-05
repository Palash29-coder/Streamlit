from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parents[2])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import pandas as pd
import pymupdf
import streamlit as st
from PIL import Image, ImageDraw

from calcaudit.models import ReviewStatus
from calcaudit.pipeline import run_audit
from calcaudit.report.excel_exporter import export_excel_report
from calcaudit.report.json_exporter import export_json_reports
from calcaudit.report.pdf_exporter import export_pdf_report
from calcaudit.store.sqlite_store import SQLiteStore

st.set_page_config(page_title="CalcAudit-DPR Workbench", layout="wide")


def _render_pdf_page_with_highlight(
    pdf_path: str, page_num: int, bbox: list[float] | None
) -> Image.Image | None:
    try:
        doc = pymupdf.open(pdf_path)
        if page_num < 1 or page_num > len(doc):
            doc.close()
            return None
        page = doc[page_num - 1]
        zoom = 150.0 / 72.0
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        import io

        img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGBA")
        if bbox:
            draw = ImageDraw.Draw(img)
            x0, y0, x1, y1 = [c * zoom for c in bbox]
            draw.rectangle([x0, y0, x1, y1], outline=(220, 38, 38, 255), width=4)
        doc.close()
        return img
    except Exception:
        return None


def main() -> None:
    st.title("CalcAudit-DPR — Evidence-First DPR Auditor")
    st.caption("Offline neuro-symbolic workbench: LLMs read, deterministic code decides.")

    db_path = st.sidebar.text_input("SQLite DB Path", value="calcaudit.db")
    store = SQLiteStore(db_path)

    st.sidebar.header("1. Load DPR Project")
    folder_input = st.sidebar.text_input(
        "Project Folder Path",
        value=str(Path("tests/fixtures/sample_dpr").resolve())
        if Path("tests/fixtures/sample_dpr").exists()
        else "",
    )
    uploaded_files = st.sidebar.file_uploader(
        "Or upload DPR files (PDF, XLSX, PPTX, DOCX)",
        type=["pdf", "xlsx", "pptx", "docx"],
        accept_multiple_files=True,
    )

    if st.sidebar.button("Run Audit", type="primary"):
        target_dir: Path | None = None
        if uploaded_files:
            tmp_dir = Path(tempfile.mkdtemp(prefix="calcaudit_upload_"))
            for uf in uploaded_files:
                (tmp_dir / uf.name).write_bytes(uf.read())
            target_dir = tmp_dir
        elif folder_input and Path(folder_input).is_dir():
            target_dir = Path(folder_input)

        if target_dir is None:
            st.error("Please provide a valid project folder path or upload DPR files.")
        else:
            with st.spinner("Running deterministic audit engines..."):
                summary, units, fact_store = run_audit(target_dir)
                store.save_audit(summary, facts=fact_store.facts)
                st.session_state["current_audit_id"] = summary.audit_id
                st.session_state["units_by_doc"] = {
                    (u.doc, str(u.page)): u for u in units
                }
                st.session_state["summary"] = summary
            st.success(f"Audit complete: {summary.audit_id} ({summary.total_findings} findings)")

    # Select existing audit if available
    audits = store.list_audits()
    if not audits:
        st.info("No audits in database yet. Select a folder or upload files and click 'Run Audit'.")
        return

    audit_ids = [a["audit_id"] for a in audits]
    default_idx = 0
    if "current_audit_id" in st.session_state and st.session_state["current_audit_id"] in audit_ids:
        default_idx = audit_ids.index(st.session_state["current_audit_id"])
    selected_audit_id = st.sidebar.selectbox("Audit Run", audit_ids, index=default_idx)

    coverage = store.get_coverage(selected_audit_id)
    findings = store.get_findings(selected_audit_id)

    # Prominent Coverage & Not-Verified banner
    not_verified = [c for c in coverage if "not_verified" in c.flags]
    col_m1, col_m2, col_m3, col_m4 = st.columns(4)
    col_m1.metric("Total Units", len(coverage))
    col_m2.metric("Not Verified Units", len(not_verified))
    col_m3.metric("Total Findings", len(findings))
    col_m4.metric(
        "Needs Human Check",
        sum(1 for f in findings if f.needs_human_check),
    )

    if not_verified:
        st.warning(
            f"{len(not_verified)} page(s)/unit(s) failed text extraction or lack OCR and are marked 'not_verified'."
        )

    tab_findings, tab_coverage, tab_export = st.tabs(
        ["Findings Workbench", "Coverage Log", "Exports & Regression"]
    )

    with tab_findings:
        f_col1, f_col2, f_col3, f_col4 = st.columns(4)
        cats = ["All"] + sorted({f.category.value for f in findings})
        sevs = ["All"] + sorted({f.severity.value for f in findings})
        engs = ["All"] + sorted({f.engine for f in findings})
        stats = ["All"] + [s.value for s in ReviewStatus]

        sel_cat = f_col1.selectbox("Category", cats)
        sel_sev = f_col2.selectbox("Severity", sevs)
        sel_eng = f_col3.selectbox("Engine", engs)
        sel_stat = f_col4.selectbox("Status", stats)

        filtered = [
            f
            for f in findings
            if (sel_cat == "All" or f.category.value == sel_cat)
            and (sel_sev == "All" or f.severity.value == sel_sev)
            and (sel_eng == "All" or f.engine == sel_eng)
            and (sel_stat == "All" or f.status.value == sel_stat)
        ]

        if not filtered:
            st.info("No findings match the current filters.")
        else:
            finding_labels = [
                f"[{f.severity.value}] {f.rule_id} — {f.title} ({f.status.value})"
                for f in filtered
            ]
            chosen_idx = st.selectbox(
                "Select Finding",
                range(len(filtered)),
                format_func=lambda i: finding_labels[i],
            )
            fnd = filtered[chosen_idx]

            left_pane, right_pane = st.columns([1, 1])

            with left_pane:
                st.subheader(fnd.title)
                st.markdown(
                    f"**Category:** `{fnd.category.value}` | **Severity:** `{fnd.severity.value}` | "
                    f"**Rule:** `{fnd.rule_id}` (`verified={fnd.verified_rule}`)"
                )
                if fnd.needs_human_check:
                    st.warning("Low extraction confidence (< 0.85): Needs Human Check")
                st.write(fnd.description)
                st.markdown(f"**Suggested Action:** {fnd.suggested_action}")
                st.markdown("**Evidence A:**")
                st.json(fnd.evidence_a.model_dump())
                if fnd.evidence_b:
                    st.markdown("**Evidence B:**")
                    st.json(fnd.evidence_b.model_dump())

                st.divider()
                st.markdown("**Reviewer Decision**")
                note = st.text_input(
                    "Reason / Reviewer Note",
                    value=fnd.reviewer_note or "",
                    key=f"note_{fnd.id}",
                )
                b1, b2, b3 = st.columns(3)
                if b1.button("Accept", key=f"acc_{fnd.id}"):
                    store.update_finding_status(fnd.id, ReviewStatus.ACCEPTED, note)
                    st.rerun()
                if b2.button("Reject", key=f"rej_{fnd.id}"):
                    store.update_finding_status(fnd.id, ReviewStatus.REJECTED, note)
                    st.rerun()
                if b3.button("Needs Info", key=f"ni_{fnd.id}"):
                    store.update_finding_status(fnd.id, ReviewStatus.NEEDS_INFO, note)
                    st.rerun()

            with right_pane:
                st.subheader("Source Preview")
                units_map = st.session_state.get("units_by_doc", {})
                ptr = fnd.evidence_a
                st.caption(f"{ptr.doc} — Unit: {ptr.page} {ptr.cell or ''}")
                unit_obj = units_map.get((ptr.doc, str(ptr.page)))
                if unit_obj and unit_obj.file_type == "pdf" and isinstance(ptr.page, int):
                    img = _render_pdf_page_with_highlight(
                        unit_obj.file_path, ptr.page, ptr.bbox
                    )
                    if img is not None:
                        st.image(img, use_container_width=True)
                    else:
                        st.text_area("Extracted Text", unit_obj.text, height=400)
                elif unit_obj:
                    st.text_area("Extracted Content", unit_obj.text, height=400)
                else:
                    st.code(ptr.raw_text or "Source preview available when audited in current session.")

    with tab_coverage:
        st.subheader("Document Unit Coverage Log")
        cov_df = pd.DataFrame(
            [
                {
                    "Document": c.doc,
                    "Page/Slide/Sheet": str(c.page),
                    "Type": c.type.value,
                    "Confidence": c.extraction_confidence,
                    "OCR Status": c.ocr_status.value,
                    "Flags": ", ".join(c.flags) or "-",
                }
                for c in coverage
            ]
        )
        st.dataframe(cov_df, use_container_width=True)

    with tab_export:
        st.subheader("Export Rejected Findings as Regression Test Cases")
        reg_cases = store.export_rejected_regression_cases(selected_audit_id)
        st.write(f"Rejected findings ready for regression export: **{len(reg_cases)}**")
        st.download_button(
            "Download Regression Cases JSON",
            data=json.dumps(reg_cases, indent=2),
            file_name=f"regression_cases_{selected_audit_id}.json",
            mime="application/json",
        )


if __name__ == "__main__":
    main()
