from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from calcaudit.models import (
    DocumentUnit,
    EvidencePointer,
    Finding,
    FindingCategory,
    PageType,
    Severity,
)

_NUM_CLEAN_RE = re.compile(r"[^\d.\-]")


def _to_decimal(raw: object) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, Decimal):
        return raw
    if isinstance(raw, (int, float)):
        try:
            return Decimal(str(raw))
        except InvalidOperation:
            return None
    s = str(raw).strip().replace(",", "")
    if not s or s.startswith("="):
        return None
    cleaned = _NUM_CLEAN_RE.sub("", s)
    if not cleaned or cleaned in {"-", ".", "-."}:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def audit_boq_units(
    units: list[DocumentUnit],
    abs_tolerance: Decimal = Decimal("1.00"),
    rel_tolerance: Decimal = Decimal("0.005"),
) -> list[Finding]:
    """Audit BOQ tables for qty * rate = amount, subtotals, grand totals, and GST/contingency roll-ups."""
    findings: list[Finding] = []

    for unit in units:
        if unit.page_type not in (PageType.BOQ, PageType.COST_SUMMARY, PageType.TABLE):
            has_boq_headers = any(
                any("qty" in h.lower() or "quantity" in h.lower() for h in t.headers)
                and any("rate" in h.lower() for h in t.headers)
                and any("amount" in h.lower() for h in t.headers)
                for t in unit.tables
            )
            if not has_boq_headers:
                continue

        for tbl in unit.tables:
            headers_l = [h.strip().lower() for h in tbl.headers]
            qty_idx = next((i for i, h in enumerate(headers_l) if "qty" in h or "quantity" in h), None)
            rate_idx = next((i for i, h in enumerate(headers_l) if "rate" in h), None)
            amt_idx = next((i for i, h in enumerate(headers_l) if "amount" in h or "total" in h), None)
            desc_idx = next(
                (i for i, h in enumerate(headers_l) if "desc" in h or "item" in h or "particular" in h),
                0,
            )

            if amt_idx is None:
                continue

            running_subtotal = Decimal("0")
            section_subtotal = Decimal("0")
            last_subtotal_value: Decimal | None = None

            for r_idx, row in enumerate(tbl.rows, start=2):
                if amt_idx >= len(row):
                    continue
                label = row[desc_idx].strip() if desc_idx < len(row) else f"Row {r_idx}"
                label_l = label.lower()
                stated_amt = _to_decimal(row[amt_idx])

                if any(k in label_l for k in ("subtotal", "sub-total", "sub total")):
                    if stated_amt is not None and section_subtotal > 0:
                        diff = abs(stated_amt - section_subtotal)
                        tol = max(abs_tolerance, section_subtotal * rel_tolerance)
                        if diff > tol:
                            findings.append(
                                Finding(
                                    category=FindingCategory.CALCULATION_ERRORS,
                                    engine="calculation.boq",
                                    rule_id="BOQ-SUBTOTAL",
                                    severity=Severity.CRITICAL,
                                    title=f"BOQ Subtotal Mismatch in {unit.doc}",
                                    description=(
                                        f"Subtotal row '{label}' states {stated_amt}, "
                                        f"but sum of preceding items is {section_subtotal} (diff {diff})."
                                    ),
                                    evidence_a=EvidencePointer(
                                        doc=unit.doc,
                                        page=unit.page,
                                        cell=f"Row {r_idx} Col {amt_idx + 1}",
                                        stated_value=str(stated_amt),
                                        recomputed_value=str(section_subtotal),
                                        raw_text=" | ".join(row),
                                        confidence=unit.coverage.extraction_confidence,
                                    ),
                                    suggested_action="Recompute BOQ section subtotal from line-item amounts.",
                                    confidence=unit.coverage.extraction_confidence,
                                    verified_rule=True,
                                    root_cause_key=f"boq_subtotal:{unit.doc}:{unit.page}:{r_idx}",
                                )
                            )
                    last_subtotal_value = stated_amt if stated_amt is not None else section_subtotal
                    section_subtotal = Decimal("0")
                    continue

                if any(k in label_l for k in ("grand total", "total cost", "total amount")):
                    expected_total = running_subtotal
                    if stated_amt is not None and expected_total > 0:
                        diff = abs(stated_amt - expected_total)
                        tol = max(abs_tolerance, expected_total * rel_tolerance)
                        if diff > tol:
                            findings.append(
                                Finding(
                                    category=FindingCategory.CALCULATION_ERRORS,
                                    engine="calculation.boq",
                                    rule_id="BOQ-GRAND-TOTAL",
                                    severity=Severity.CRITICAL,
                                    title=f"BOQ Grand Total Mismatch in {unit.doc}",
                                    description=(
                                        f"Grand total row '{label}' states {stated_amt}, "
                                        f"but sum of line items/add-ons is {expected_total} (diff {diff})."
                                    ),
                                    evidence_a=EvidencePointer(
                                        doc=unit.doc,
                                        page=unit.page,
                                        cell=f"Row {r_idx} Col {amt_idx + 1}",
                                        stated_value=str(stated_amt),
                                        recomputed_value=str(expected_total),
                                        raw_text=" | ".join(row),
                                        confidence=unit.coverage.extraction_confidence,
                                    ),
                                    suggested_action="Verify BOQ grand total roll-up formula.",
                                    confidence=unit.coverage.extraction_confidence,
                                    verified_rule=True,
                                    root_cause_key=f"boq_grand_total:{unit.doc}:{unit.page}:{r_idx}",
                                )
                            )
                    continue

                if any(k in label_l for k in ("gst", "contingency", "escalation")):
                    pct_m = re.search(r"(\d+(?:\.\d+)?)\s*%", label_l)
                    base = last_subtotal_value if last_subtotal_value is not None else running_subtotal
                    if pct_m and stated_amt is not None and base > 0:
                        pct = Decimal(pct_m.group(1)) / Decimal("100")
                        expected_addon = (base * pct).quantize(Decimal("0.01"))
                        diff = abs(stated_amt - expected_addon)
                        tol = max(abs_tolerance, expected_addon * rel_tolerance)
                        if diff > tol:
                            findings.append(
                                Finding(
                                    category=FindingCategory.CALCULATION_ERRORS,
                                    engine="calculation.boq",
                                    rule_id="BOQ-ROLLUP",
                                    severity=Severity.MAJOR,
                                    title=f"BOQ Add-on Roll-up Mismatch ({label})",
                                    description=(
                                        f"Row '{label}' states {stated_amt}, but {pct_m.group(1)}% of "
                                        f"base {base} is {expected_addon}."
                                    ),
                                    evidence_a=EvidencePointer(
                                        doc=unit.doc,
                                        page=unit.page,
                                        cell=f"Row {r_idx} Col {amt_idx + 1}",
                                        stated_value=str(stated_amt),
                                        recomputed_value=str(expected_addon),
                                        raw_text=" | ".join(row),
                                        confidence=unit.coverage.extraction_confidence,
                                    ),
                                    suggested_action="Recalculate GST/contingency/escalation percentage against base cost.",
                                    confidence=unit.coverage.extraction_confidence,
                                    verified_rule=True,
                                    root_cause_key=f"boq_rollup:{unit.doc}:{unit.page}:{r_idx}",
                                )
                            )
                    if stated_amt is not None:
                        running_subtotal += stated_amt
                    continue

                if qty_idx is not None and rate_idx is not None:
                    qty = _to_decimal(row[qty_idx]) if qty_idx < len(row) else None
                    rate = _to_decimal(row[rate_idx]) if rate_idx < len(row) else None
                    if qty is not None and rate is not None and stated_amt is not None:
                        expected_amt = (qty * rate).quantize(Decimal("0.01"))
                        diff = abs(stated_amt - expected_amt)
                        tol = max(abs_tolerance, expected_amt * rel_tolerance)
                        if diff > tol:
                            findings.append(
                                Finding(
                                    category=FindingCategory.CALCULATION_ERRORS,
                                    engine="calculation.boq",
                                    rule_id="BOQ-LINE-ARITHMETIC",
                                    severity=Severity.CRITICAL,
                                    title=f"BOQ Line-Item Arithmetic Error ({label[:40]})",
                                    description=(
                                        f"For '{label}', Qty ({qty}) x Rate ({rate}) = {expected_amt}, "
                                        f"but stated Amount is {stated_amt} (diff {diff})."
                                    ),
                                    evidence_a=EvidencePointer(
                                        doc=unit.doc,
                                        page=unit.page,
                                        cell=f"Row {r_idx} Col {amt_idx + 1}",
                                        stated_value=str(stated_amt),
                                        recomputed_value=str(expected_amt),
                                        raw_text=" | ".join(row),
                                        confidence=unit.coverage.extraction_confidence,
                                    ),
                                    suggested_action="Correct the line-item Amount to equal Qty x Rate.",
                                    confidence=unit.coverage.extraction_confidence,
                                    verified_rule=True,
                                    root_cause_key=f"boq_line:{unit.doc}:{unit.page}:{r_idx}",
                                )
                            )
                if stated_amt is not None:
                    section_subtotal += stated_amt
                    running_subtotal += stated_amt

    return findings
