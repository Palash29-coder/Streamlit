from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from calcaudit.graph.fact_store import FactStore
from calcaudit.models import (
    EvidencePointer,
    Fact,
    Finding,
    FindingCategory,
    Severity,
)

_UNIT_FACTORS: dict[str, tuple[str, float]] = {
    "km": ("m", 1000.0),
    "m": ("m", 1.0),
    "cm": ("m", 0.01),
    "mm": ("m", 0.001),
    "year": ("years", 1.0),
    "years": ("years", 1.0),
    "yr": ("years", 1.0),
    "yrs": ("years", 1.0),
    "kmph": ("kmph", 1.0),
    "km/h": ("kmph", 1.0),
    "msa": ("MSA", 1.0),
    "%": ("%", 1.0),
    "lanes": ("lanes", 1.0),
}


def normalize_unit_value(value: Any, unit: str | None) -> tuple[Any, str | None]:
    if not isinstance(value, (int, float)) or not unit:
        return value, unit
    u_l = unit.strip().lower()
    if u_l in _UNIT_FACTORS:
        canon_u, factor = _UNIT_FACTORS[u_l]
        return float(value) * factor, canon_u
    return float(value), unit


def load_reconciliation_tolerances(yaml_path: str | Path | None = None) -> dict[str, dict[str, Any]]:
    path = (
        Path(yaml_path)
        if yaml_path
        else Path(__file__).resolve().parents[1] / "rules" / "reconciliation_tolerances.yaml"
    )
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data.get("attributes", {})


def audit_reconciliation(
    fact_store: FactStore,
    tolerances_path: str | Path | None = None,
) -> list[Finding]:
    """Group facts by (entity_id, attribute), normalize units, and compare against YAML tolerances."""
    tol_cfg = load_reconciliation_tolerances(tolerances_path)
    grouped = fact_store.group_by_entity_attribute()
    findings: list[Finding] = []

    for (entity_id, attr), facts in grouped.items():
        if len(facts) < 2:
            continue
        cfg = tol_cfg.get(attr, tol_cfg.get("default", {"mode": "relative", "tolerance": 0.02, "severity": "Minor"}))
        mode = cfg.get("mode", "relative")
        tol = float(cfg.get("tolerance", 0.02))
        sev_str = cfg.get("severity", "Minor")
        severity = Severity(sev_str) if sev_str in {s.value for s in Severity} else Severity.MINOR

        anchor = facts[0]
        anchor_val, anchor_unit = normalize_unit_value(anchor.value, anchor.unit)

        for other in facts[1:]:
            if other.doc == anchor.doc and other.page == anchor.page and other.value == anchor.value:
                continue
            other_val, other_unit = normalize_unit_value(other.value, other.unit)

            conflict = False
            if isinstance(anchor_val, (int, float)) and isinstance(other_val, (int, float)):
                diff = abs(float(anchor_val) - float(other_val))
                if mode == "exact":
                    conflict = diff > tol
                else:
                    denom = max(abs(float(anchor_val)), abs(float(other_val)), 1e-9)
                    conflict = (diff / denom) > tol
            else:
                conflict = str(anchor_val).strip().lower() != str(other_val).strip().lower()

            if conflict:
                min_conf = min(anchor.confidence, other.confidence)
                findings.append(
                    Finding(
                        category=FindingCategory.CONFLICTING_INFORMATION,
                        engine="reconciliation",
                        rule_id=f"REC-{attr.upper()}",
                        severity=severity,
                        title=f"Conflicting '{attr}' across DPR documents",
                        description=(
                            f"Attribute '{attr}' for entity '{entity_id}' is stated as "
                            f"{anchor.value} {anchor.unit or ''} in {anchor.doc} (p.{anchor.page}) "
                            f"versus {other.value} {other.unit or ''} in {other.doc} (p.{other.page})."
                        ),
                        evidence_a=EvidencePointer(
                            doc=anchor.doc,
                            page=anchor.page,
                            cell=anchor.cell,
                            bbox=anchor.bbox,
                            stated_value=f"{anchor.value} {anchor.unit or ''}".strip(),
                            raw_text=anchor.raw_text,
                            confidence=anchor.confidence,
                        ),
                        evidence_b=EvidencePointer(
                            doc=other.doc,
                            page=other.page,
                            cell=other.cell,
                            bbox=other.bbox,
                            stated_value=f"{other.value} {other.unit or ''}".strip(),
                            raw_text=other.raw_text,
                            confidence=other.confidence,
                        ),
                        suggested_action=f"Reconcile '{attr}' across {anchor.doc} and {other.doc} to a single authoritative value.",
                        confidence=min_conf,
                        verified_rule=True,
                        root_cause_key=f"reconcile:{entity_id}:{attr}",
                    )
                )
                break  # one finding per (entity, attribute) group against anchor

    return findings
