from __future__ import annotations

import re
from collections import Counter

from calcaudit.models import (
    DocumentUnit,
    EvidencePointer,
    Finding,
    FindingCategory,
    Severity,
)

_HIGHWAY_RE = re.compile(r"\b((?:NH|SH|MDR|NE)\s*[-]?\s*\d+[A-Z]?)\b", re.IGNORECASE)
_PIU_RE = re.compile(r"\b(PIU\s*[-–:]?\s*[A-Z][A-Za-z\s]{2,25}?)(?=[,.\n;]|$)")


def _normalize_hw(raw: str) -> str:
    return re.sub(r"[\s-]+", "-", raw.strip().upper())


def audit_integrity(units: list[DocumentUnit]) -> list[Finding]:
    """Detect copy-paste / foreign project identifier contamination across highway numbers and PIU offices."""
    if not units:
        return []

    hw_occurrences: list[tuple[str, DocumentUnit, str]] = []
    piu_occurrences: list[tuple[str, DocumentUnit, str]] = []

    for u in units:
        full_text = f"{u.text}\n{u.notes}"
        for m in _HIGHWAY_RE.finditer(full_text):
            hw_occurrences.append((_normalize_hw(m.group(1)), u, m.group(0)))
        for m in _PIU_RE.finditer(full_text):
            norm_piu = re.sub(r"\s+", " ", m.group(1).strip())
            piu_occurrences.append((norm_piu, u, m.group(0)))

    findings: list[Finding] = []

    # Check Highway Numbers against canonical (most frequent) highway number
    if hw_occurrences:
        counts = Counter(hw for hw, _, _ in hw_occurrences)
        canonical_hw, _ = counts.most_common(1)[0]
        anchor_u, anchor_raw = next((u, raw) for hw, u, raw in hw_occurrences if hw == canonical_hw)

        seen_foreign: set[str] = set()
        for hw, u, raw in hw_occurrences:
            if hw != canonical_hw and hw not in seen_foreign:
                seen_foreign.add(hw)
                findings.append(
                    Finding(
                        category=FindingCategory.INTEGRITY_CONTAMINATION,
                        engine="integrity",
                        rule_id="INT-FOREIGN-HIGHWAY",
                        severity=Severity.CRITICAL,
                        title=f"Foreign Highway Identifier '{hw}' (Expected '{canonical_hw}')",
                        description=(
                            f"Found highway reference '{raw}' ({hw}) in {u.doc} (p.{u.page}), "
                            f"which differs from the canonical project highway '{canonical_hw}' "
                            f"established in {anchor_u.doc} (p.{anchor_u.page})."
                        ),
                        evidence_a=EvidencePointer(
                            doc=u.doc,
                            page=u.page,
                            stated_value=hw,
                            raw_text=raw,
                            confidence=u.coverage.extraction_confidence,
                        ),
                        evidence_b=EvidencePointer(
                            doc=anchor_u.doc,
                            page=anchor_u.page,
                            stated_value=canonical_hw,
                            raw_text=anchor_raw,
                            confidence=anchor_u.coverage.extraction_confidence,
                        ),
                        suggested_action=f"Verify whether '{hw}' is copy-paste contamination and replace with '{canonical_hw}' if erroneous.",
                        confidence=min(u.coverage.extraction_confidence, anchor_u.coverage.extraction_confidence),
                        verified_rule=True,
                        root_cause_key=f"foreign_hw:{hw}",
                    )
                )

    # Check PIU offices against canonical PIU
    if piu_occurrences:
        counts = Counter(p.lower() for p, _, _ in piu_occurrences)
        canonical_piu_l, _ = counts.most_common(1)[0]
        canonical_piu, anchor_u, anchor_raw = next(
            (p, u, raw) for p, u, raw in piu_occurrences if p.lower() == canonical_piu_l
        )
        seen_foreign_piu: set[str] = set()
        for piu, u, raw in piu_occurrences:
            if piu.lower() != canonical_piu_l and piu.lower() not in seen_foreign_piu:
                seen_foreign_piu.add(piu.lower())
                findings.append(
                    Finding(
                        category=FindingCategory.INTEGRITY_CONTAMINATION,
                        engine="integrity",
                        rule_id="INT-FOREIGN-PIU",
                        severity=Severity.MAJOR,
                        title=f"Foreign PIU Office '{piu}' (Expected '{canonical_piu}')",
                        description=(
                            f"Found PIU reference '{raw}' in {u.doc} (p.{u.page}), "
                            f"which differs from canonical project PIU '{canonical_piu}'."
                        ),
                        evidence_a=EvidencePointer(
                            doc=u.doc,
                            page=u.page,
                            stated_value=piu,
                            raw_text=raw,
                            confidence=u.coverage.extraction_confidence,
                        ),
                        evidence_b=EvidencePointer(
                            doc=anchor_u.doc,
                            page=anchor_u.page,
                            stated_value=canonical_piu,
                            raw_text=anchor_raw,
                            confidence=anchor_u.coverage.extraction_confidence,
                        ),
                        suggested_action=f"Verify PIU office reference '{piu}' against project jurisdiction.",
                        confidence=min(u.coverage.extraction_confidence, anchor_u.coverage.extraction_confidence),
                        verified_rule=True,
                        root_cause_key=f"foreign_piu:{piu.lower()}",
                    )
                )

    return findings
