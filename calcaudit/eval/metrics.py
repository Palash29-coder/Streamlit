from __future__ import annotations

from dataclasses import dataclass

from calcaudit.eval.error_injector import InjectedDefect
from calcaudit.models import Finding, FindingCategory


@dataclass
class CategoryMetrics:
    category: str
    tp: int
    fp: int
    fn: int
    precision: float
    recall: float
    f1: float


@dataclass
class EvalMetrics:
    per_category: list[CategoryMetrics]
    micro_precision: float
    micro_recall: float
    micro_f1: float
    macro_precision: float
    macro_recall: float
    macro_f1: float
    page_localisation_accuracy: float


def _safe_div(num: float, den: float) -> float:
    return num / den if den > 0 else 0.0


def compute_metrics(
    manifest: list[InjectedDefect],
    findings: list[Finding],
) -> EvalMetrics:
    """Compute TP/FP/FN, Precision/Recall/F1 per category, micro/macro averages, and page localisation."""
    # Match each manifest defect to at most one finding in the same category (preferring same doc+page)
    matched_finding_ids: set[str] = set()
    matched_defects: list[tuple[InjectedDefect, Finding]] = []

    for d in manifest:
        # First pass: exact category + doc + page match
        match = next(
            (
                f
                for f in findings
                if f.id not in matched_finding_ids
                and f.category.value == d.category
                and (
                    (f.evidence_a.doc == d.doc and str(f.evidence_a.page) == str(d.page))
                    or (f.evidence_b and f.evidence_b.doc == d.doc and str(f.evidence_b.page) == str(d.page))
                )
            ),
            None,
        )
        # Second pass: category match (for localisation accuracy tracking)
        if match is None:
            match = next(
                (
                    f
                    for f in findings
                    if f.id not in matched_finding_ids and f.category.value == d.category
                ),
                None,
            )
        if match is not None:
            matched_finding_ids.add(match.id)
            matched_defects.append((d, match))

    per_cat: list[CategoryMetrics] = []
    total_tp = 0
    total_fp = 0
    total_fn = 0

    for cat in [c.value for c in FindingCategory]:
        cat_manifest = [d for d in manifest if d.category == cat]
        cat_findings = [f for f in findings if f.category.value == cat]
        tp = sum(1 for d, _ in matched_defects if d.category == cat)
        fn = len(cat_manifest) - tp
        fp = len(cat_findings) - tp
        total_tp += tp
        total_fp += fp
        total_fn += fn

        prec = _safe_div(tp, tp + fp)
        rec = _safe_div(tp, tp + fn)
        f1 = _safe_div(2 * prec * rec, prec + rec)
        per_cat.append(
            CategoryMetrics(
                category=cat,
                tp=tp,
                fp=fp,
                fn=fn,
                precision=round(prec, 4),
                recall=round(rec, 4),
                f1=round(f1, 4),
            )
        )

    micro_p = _safe_div(total_tp, total_tp + total_fp)
    micro_r = _safe_div(total_tp, total_tp + total_fn)
    micro_f1 = _safe_div(2 * micro_p * micro_r, micro_p + micro_r)

    active_cats = [c for c in per_cat if (c.tp + c.fp + c.fn) > 0]
    macro_p = _safe_div(sum(c.precision for c in active_cats), len(active_cats))
    macro_r = _safe_div(sum(c.recall for c in active_cats), len(active_cats))
    macro_f1 = _safe_div(sum(c.f1 for c in active_cats), len(active_cats))

    loc_hits = 0
    for d, f in matched_defects:
        a_match = f.evidence_a.doc == d.doc and str(f.evidence_a.page) == str(d.page)
        b_match = bool(
            f.evidence_b and f.evidence_b.doc == d.doc and str(f.evidence_b.page) == str(d.page)
        )
        if a_match or b_match:
            loc_hits += 1
    loc_acc = _safe_div(loc_hits, len(matched_defects))

    return EvalMetrics(
        per_category=per_cat,
        micro_precision=round(micro_p, 4),
        micro_recall=round(micro_r, 4),
        micro_f1=round(micro_f1, 4),
        macro_precision=round(macro_p, 4),
        macro_recall=round(macro_r, 4),
        macro_f1=round(macro_f1, 4),
        page_localisation_accuracy=round(loc_acc, 4),
    )
