from __future__ import annotations

from calcaudit.models import ExtractedTable, PageType


def classify_unit(
    text: str,
    tables: list[ExtractedTable] | None = None,
    sheet_name: str | None = None,
    file_type: str = "pdf",
) -> PageType:
    """Classify a page, slide, or sheet into a semantic PageType."""
    combined = f"{sheet_name or ''} {text}".lower()
    tables = tables or []

    # Check title block / cover
    if any(
        kw in combined
        for kw in ("drawing no", "title block", "drg. no", "checked by", "approved by", "scale :")
    ):
        return PageType.TITLE_BLOCK

    # Check BOQ
    if any(
        kw in combined
        for kw in (
            "bill of quantities",
            "boq",
            "item no",
            "qty",
            "quantity",
            "unit rate",
            "sor",
            "abstract of cost",
        )
    ) and (
        "rate" in combined or "amount" in combined or file_type == "xlsx"
    ):
        if "abstract" in combined or "cost summary" in combined or "grand total" in combined:
            if "bill of quantities" not in combined and "item no" not in combined:
                return PageType.COST_SUMMARY
        return PageType.BOQ

    if any(
        kw in combined
        for kw in ("cost summary", "abstract of cost", "project cost", "total project cost", "summary of cost")
    ):
        return PageType.COST_SUMMARY

    if any(
        kw in combined
        for kw in (
            "traffic survey",
            "aadt",
            "cvpd",
            "axle load",
            "trial pit",
            "cbr",
            "topographical survey",
            "geotechnical",
            "soil investigation",
            "pcu",
        )
    ):
        return PageType.SURVEY

    if any(
        kw in combined
        for kw in (
            "plan and profile",
            "cross section",
            "gad",
            "general arrangement drawing",
            "typical cross section",
            "tcs",
            "alignment drawing",
        )
    ):
        return PageType.DRAWING

    if tables and len(tables[0].rows) >= 2 and len(text.strip()) < 1500:
        return PageType.TABLE

    if len(text.strip()) >= 40:
        return PageType.NARRATIVE

    return PageType.UNKNOWN
