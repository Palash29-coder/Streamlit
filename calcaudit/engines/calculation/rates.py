from __future__ import annotations

import statistics
from collections import defaultdict

from calcaudit.engines.calculation.boq import _to_decimal
from calcaudit.models import (
    DocumentUnit,
    EvidencePointer,
    Finding,
    FindingCategory,
    PageType,
    Severity,
)


def _classify_item_family(description: str) -> str:
    low = description.lower()
    if any(k in low for k in ("bituminous", "dbm", "bc", "wmm", "gsb", "prime coat", "tack coat", "pavement")):
        return "pavement_works"
    if any(k in low for k in ("concrete", "rcc", "pcc", "m25", "m30", "m35", "m40", "steel", "rebar", "reinforcement")):
        return "structural_concrete_steel"
    if any(k in low for k in ("earthwork", "excavation", "embankment", "subgrade", "clearing")):
        return "earthwork"
    if any(k in low for k in ("sign", "marking", "guardrail", "crash barrier", "delineator")):
        return "road_furniture"
    return "general"


def audit_rate_outliers(
    units: list[DocumentUnit],
    z_threshold: float = 3.5,
    min_family_size: int = 4,
) -> list[Finding]:
    """Detect unit rate outliers within item families using median/MAD robust z-score."""
    family_items: dict[str, list[dict]] = defaultdict(list)

    for u in units:
        if u.page_type not in (PageType.BOQ, PageType.COST_SUMMARY, PageType.TABLE):
            continue
        for tbl in u.tables:
            headers_l = [h.strip().lower() for h in tbl.headers]
            rate_idx = next((i for i, h in enumerate(headers_l) if "rate" in h), None)
            desc_idx = next(
                (i for i, h in enumerate(headers_l) if "desc" in h or "item" in h or "particular" in h),
                0,
            )
            if rate_idx is None:
                continue
            for r_idx, row in enumerate(tbl.rows, start=2):
                if rate_idx >= len(row):
                    continue
                desc = row[desc_idx].strip() if desc_idx < len(row) else f"Row {r_idx}"
                if any(k in desc.lower() for k in ("total", "subtotal", "gst", "contingency", "escalation")):
                    continue
                rate_dec = _to_decimal(row[rate_idx])
                if rate_dec is None or rate_dec <= 0:
                    continue
                fam = _classify_item_family(desc)
                family_items[fam].append(
                    {
                        "doc": u.doc,
                        "page": u.page,
                        "cell": f"Row {r_idx} Col {rate_idx + 1}",
                        "desc": desc,
                        "rate": float(rate_dec),
                        "raw_text": " | ".join(row),
                        "confidence": u.coverage.extraction_confidence,
                    }
                )

    findings: list[Finding] = []
    for fam, items in family_items.items():
        if len(items) < min_family_size:
            continue
        rates = [it["rate"] for it in items]
        med = statistics.median(rates)
        abs_devs = [abs(r - med) for r in rates]
        mad = statistics.median(abs_devs)
        if mad == 0:
            continue

        for it in items:
            robust_z = 0.6745 * abs(it["rate"] - med) / mad
            if robust_z > z_threshold:
                findings.append(
                    Finding(
                        category=FindingCategory.CALCULATION_ERRORS,
                        engine="calculation.rates",
                        rule_id="RATE-OUTLIER-MAD",
                        severity=Severity.MAJOR,
                        title=f"Unit Rate Outlier in '{fam}' ({it['desc'][:35]})",
                        description=(
                            f"Unit rate {it['rate']:.2f} for '{it['desc']}' has robust z-score "
                            f"{robust_z:.2f} (> {z_threshold}) against family '{fam}' "
                            f"(median={med:.2f}, MAD={mad:.2f})."
                        ),
                        evidence_a=EvidencePointer(
                            doc=it["doc"],
                            page=it["page"],
                            cell=it["cell"],
                            stated_value=it["rate"],
                            recomputed_value=round(med, 2),
                            raw_text=it["raw_text"],
                            confidence=it["confidence"],
                        ),
                        evidence_b=EvidencePointer(
                            doc=it["doc"],
                            page=it["page"],
                            stated_value=f"median={med:.2f}, MAD={mad:.2f}, n={len(items)}",
                            raw_text=f"Family '{fam}' robust statistics",
                            confidence=1.0,
                        ),
                        suggested_action="Verify unit rate against applicable Schedule of Rates (SoR) and unit of measurement.",
                        confidence=it["confidence"],
                        verified_rule=True,
                        root_cause_key=f"rate_outlier:{fam}:{it['doc']}:{it['cell']}",
                    )
                )

    return findings
