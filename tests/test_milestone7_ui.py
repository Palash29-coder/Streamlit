from __future__ import annotations

from pathlib import Path

from calcaudit.ui.app import _render_pdf_page_with_highlight


def test_streamlit_workbench_import_and_pdf_highlight() -> None:
    pdf_path = Path(__file__).resolve().parent / "fixtures" / "sample_dpr" / "main_report.pdf"
    img = _render_pdf_page_with_highlight(str(pdf_path), page_num=1, bbox=[72.0, 72.0, 200.0, 100.0])
    assert img is not None
    assert img.size[0] > 100 and img.size[1] > 100
