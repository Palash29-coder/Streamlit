from __future__ import annotations

from calcaudit.models import Finding, Severity

_SEVERITY_WEIGHTS = {
    Severity.CRITICAL: 10.0,
    Severity.MAJOR: 5.0,
    Severity.MINOR: 2.0,
    Severity.ADVISORY: 1.0,
}


def _estimate_financial_impact(finding: Finding) -> float:
    """Estimate financial impact multiplier from numeric delta when computable, else 1.0."""
    try:
        s_val = finding.evidence_a.stated_value
        r_val = finding.evidence_a.recomputed_value
        if s_val is not None and r_val is not None:
            diff = abs(float(s_val) - float(r_val))
            if diff > 0:
                return 1.0 + min(diff / 10000.0, 100.0)
    except (TypeError, ValueError):
        pass
    return 1.0


def triage_findings(findings: list[Finding]) -> list[Finding]:
    """Compute priority_score, deduplicate by root_cause_key, and sort descending."""
    scored: list[Finding] = []
    for f in findings:
        sev_w = _SEVERITY_WEIGHTS.get(f.severity, 1.0)
        fin = _estimate_financial_impact(f)
        f.priority_score = round(sev_w * f.confidence * fin, 4)
        scored.append(f)

    # Sort descending by priority_score
    scored.sort(key=lambda x: x.priority_score, reverse=True)

    # Deduplicate findings sharing the same root_cause_key
    deduped: list[Finding] = []
    seen_keys: set[str] = set()
    for f in scored:
        if f.root_cause_key:
            if f.root_cause_key in seen_keys:
                continue
            seen_keys.add(f.root_cause_key)
        deduped.append(f)

    return deduped
