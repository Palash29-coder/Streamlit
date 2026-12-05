from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from calcaudit.models import (
    DocumentUnit,
    EvidencePointer,
    Finding,
    FindingCategory,
    Severity,
)


@dataclass
class MSAInputs:
    A: float  # Initial commercial vehicles per day (CVPD)
    r: float  # Annual traffic growth rate as decimal (e.g. 0.05 for 5%)
    n: float  # Design life in years
    D: float  # Lane distribution factor
    F: float  # Vehicle damage factor (VDF)


def compute_msa(inputs: MSAInputs) -> float:
    """Compute cumulative standard axles in MSA:
    MSA = 365 * ((1 + r)^n - 1) / r * A * D * F / 1e6
    """
    if inputs.r == 0:
        growth_factor = inputs.n
    else:
        growth_factor = ((1.0 + inputs.r) ** inputs.n - 1.0) / inputs.r
    return (365.0 * growth_factor * inputs.A * inputs.D * inputs.F) / 1_000_000.0


def load_axle_load_table(yaml_path: str | Path | None = None) -> tuple[dict[str, float | None], bool]:
    path = Path(yaml_path) if yaml_path else Path(__file__).resolve().parents[2] / "rules" / "axle_loads.yaml"
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data.get("standard_axle_loads_kn", {}), bool(data.get("verified", False))


@dataclass
class AxleLoadBin:
    axle_type: str
    load_kn: float
    count: float


def compute_vdf_from_spectrum(
    bins: list[AxleLoadBin],
    total_commercial_vehicles: float,
    standard_loads_kn: dict[str, float | None] | None = None,
    exponent: float = 4.0,
) -> float | None:
    """Compute VDF from an axle-load spectrum using the 4th-power law:
    VDF = sum(count_i * (load_i / std_load_type)^4) / total_commercial_vehicles
    Returns None if any required standard axle load is TODO (None).
    """
    if total_commercial_vehicles <= 0:
        return None
    if standard_loads_kn is None:
        standard_loads_kn, _ = load_axle_load_table()

    total_esal = 0.0
    for b in bins:
        std_load = standard_loads_kn.get(b.axle_type)
        if std_load is None or std_load <= 0:
            return None
        total_esal += b.count * ((b.load_kn / std_load) ** exponent)
    return total_esal / total_commercial_vehicles


def diagnose_msa_mismatch(
    reported_msa: float,
    inputs: MSAInputs,
    doc: str,
    page: int | str,
    tolerance_rel: float = 0.02,
) -> Finding | None:
    """Recompute MSA and report which input parameter could explain a mismatch."""
    recomputed = compute_msa(inputs)
    if reported_msa == 0:
        diff_rel = abs(recomputed - reported_msa)
    else:
        diff_rel = abs(recomputed - reported_msa) / abs(reported_msa)

    if diff_rel <= tolerance_rel:
        return None

    # Check which single parameter adjustment would match reported_msa
    suspected: list[str] = []
    if inputs.A > 0:
        implied_a = inputs.A * (reported_msa / recomputed) if recomputed else 0
        suspected.append(f"A (stated {inputs.A}, implied {implied_a:.2f})")
    if inputs.F > 0:
        implied_f = inputs.F * (reported_msa / recomputed) if recomputed else 0
        suspected.append(f"VDF/F (stated {inputs.F}, implied {implied_f:.3f})")
    if inputs.D > 0:
        implied_d = inputs.D * (reported_msa / recomputed) if recomputed else 0
        suspected.append(f"D (stated {inputs.D}, implied {implied_d:.3f})")

    return Finding(
        category=FindingCategory.CALCULATION_ERRORS,
        engine="calculation.msa_vdf",
        rule_id="MSA-RECOMPUTE",
        severity=Severity.CRITICAL,
        title="MSA Calculation Mismatch",
        description=(
            f"Reported MSA is {reported_msa:.3f}, but recomputed MSA from "
            f"(A={inputs.A}, r={inputs.r}, n={inputs.n}, D={inputs.D}, F={inputs.F}) "
            f"is {recomputed:.3f}. Potential differing input(s): {'; '.join(suspected)}."
        ),
        evidence_a=EvidencePointer(
            doc=doc,
            page=page,
            stated_value=round(reported_msa, 4),
            recomputed_value=round(recomputed, 4),
            raw_text=f"Reported MSA={reported_msa}, inputs={inputs}",
            confidence=1.0,
        ),
        suggested_action="Verify A, r, n, D, and VDF inputs in the traffic/pavement design sheet.",
        confidence=1.0,
        verified_rule=True,
        root_cause_key=f"msa_mismatch:{doc}:{page}",
    )


def uses_mechanistic_design(units: list[DocumentUnit]) -> bool:
    """Return True if the report uses mechanistic-empirical design (e.g. IITPAVE / strain-based)."""
    for u in units:
        low = u.text.lower()
        if any(kw in low for kw in ("iitpave", "mechanistic-empirical", "mechanistic empirical", "tensile strain", "vertical compressive strain")):
            return True
    return False


def check_cumulative_fatigue_damage(
    ratios: list[tuple[float, float]],
    reported_sum: float | None,
    doc: str,
    page: int | str,
    tolerance: float = 0.02,
) -> list[Finding]:
    """Check Miner's cumulative fatigue damage sum: D_f = sum(N_i / N_f_i) <= 1.0."""
    findings: list[Finding] = []
    if not ratios:
        return findings
    recomputed_sum = sum(n_i / nf_i for n_i, nf_i in ratios if nf_i > 0)

    if reported_sum is not None and abs(reported_sum - recomputed_sum) > tolerance:
        findings.append(
            Finding(
                category=FindingCategory.CALCULATION_ERRORS,
                engine="calculation.msa_vdf",
                rule_id="FATIGUE-SUM-MISMATCH",
                severity=Severity.CRITICAL,
                title="Cumulative Fatigue Damage Sum Mismatch",
                description=(
                    f"Reported cumulative fatigue damage sum is {reported_sum:.4f}, "
                    f"but recomputed sum(N_i/N_f_i) is {recomputed_sum:.4f}."
                ),
                evidence_a=EvidencePointer(
                    doc=doc,
                    page=page,
                    stated_value=round(reported_sum, 4),
                    recomputed_value=round(recomputed_sum, 4),
                    raw_text=f"ratios={ratios}",
                    confidence=1.0,
                ),
                suggested_action="Recompute Miner's cumulative fatigue damage sum across load/season bins.",
                confidence=1.0,
                verified_rule=True,
            )
        )

    if recomputed_sum > 1.0:
        findings.append(
            Finding(
                category=FindingCategory.TECHNICAL_VIOLATIONS,
                engine="calculation.msa_vdf",
                rule_id="FATIGUE-EXCEEDS-ONE",
                severity=Severity.CRITICAL,
                title="Cumulative Fatigue Damage Exceeds 1.0",
                description=(
                    f"Recomputed cumulative fatigue damage sum is {recomputed_sum:.4f} (> 1.0), "
                    "indicating pavement fatigue failure before end of design life."
                ),
                evidence_a=EvidencePointer(
                    doc=doc,
                    page=page,
                    stated_value=round(reported_sum, 4) if reported_sum is not None else None,
                    recomputed_value=round(recomputed_sum, 4),
                    raw_text=f"CDF={recomputed_sum:.4f}",
                    confidence=1.0,
                ),
                suggested_action="Increase structural layer thickness or reduce tensile strain so CDF <= 1.0.",
                confidence=1.0,
                verified_rule=True,
            )
        )

    return findings
