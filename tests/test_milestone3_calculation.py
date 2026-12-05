from __future__ import annotations

import pytest

from calcaudit.engines.calculation.boq import audit_boq_units
from calcaudit.engines.calculation.msa_vdf import (
    AxleLoadBin,
    MSAInputs,
    check_cumulative_fatigue_damage,
    compute_msa,
    compute_vdf_from_spectrum,
    diagnose_msa_mismatch,
    uses_mechanistic_design,
)
from calcaudit.engines.calculation.rates import audit_rate_outliers
from calcaudit.engines.calculation.workbook_graph import audit_workbook_graph
from calcaudit.models import (
    CellRecord,
    CoverageRecord,
    DocumentUnit,
    ExtractedTable,
    PageType,
)


def test_boq_arithmetic_and_rollups() -> None:
    unit = DocumentUnit(
        doc="cost.pdf",
        file_path="cost.pdf",
        file_type="pdf",
        page=1,
        page_type=PageType.BOQ,
        tables=[
            ExtractedTable(
                doc="cost.pdf",
                page=1,
                headers=["Item", "Qty", "Rate", "Amount"],
                rows=[
                    ["Earthwork", "100", "250", "25000"],
                    ["Subgrade", "50", "400", "25000"],  # Wrong: 50*400 = 20000
                    ["Subtotal", "", "", "45000"],        # Wrong vs stated 25000+25000=50000
                    ["GST 18%", "", "", "9000"],          # 18% of 45000 = 8100 (or 9000 if base=50000)
                ],
            )
        ],
        coverage=CoverageRecord(doc="cost.pdf", page=1, type=PageType.BOQ),
    )
    findings = audit_boq_units([unit])
    rule_ids = {f.rule_id for f in findings}
    assert "BOQ-LINE-ARITHMETIC" in rule_ids
    assert "BOQ-SUBTOTAL" in rule_ids


def test_workbook_graph_ref_error_override_and_inconsistency() -> None:
    cells = [
        CellRecord(sheet="BOQ", cell="B1", row=1, col=2, cached_value="Qty"),
        CellRecord(sheet="BOQ", cell="C1", row=1, col=3, cached_value="Rate"),
        CellRecord(sheet="BOQ", cell="D1", row=1, col=4, cached_value="Amount"),
        CellRecord(sheet="BOQ", cell="D2", row=2, col=4, formula="=B2*C2", cached_value=100),
        CellRecord(sheet="BOQ", cell="D3", row=3, col=4, formula="=B3*C3", cached_value=200),
        CellRecord(sheet="BOQ", cell="D4", row=4, col=4, formula="=B4*C4", cached_value=300),
        # Hard-coded override in formula column
        CellRecord(sheet="BOQ", cell="D5", row=5, col=4, formula=None, cached_value=999),
        # Inconsistent formula in formula column
        CellRecord(sheet="BOQ", cell="D6", row=6, col=4, formula="=B6+C6", cached_value=50),
        # #REF! error cell feeding into D8
        CellRecord(sheet="BOQ", cell="D7", row=7, col=4, formula="=#REF!*C7", cached_value="#REF!"),
        CellRecord(sheet="BOQ", cell="D8", row=8, col=4, formula="=SUM(D2:D7)", cached_value="#REF!"),
    ]
    unit = DocumentUnit(
        doc="estimate.xlsx",
        file_path="estimate.xlsx",
        file_type="xlsx",
        page="BOQ",
        page_type=PageType.BOQ,
        cells=cells,
        coverage=CoverageRecord(doc="estimate.xlsx", page="BOQ", type=PageType.BOQ),
    )
    findings = audit_workbook_graph([unit])
    rule_ids = [f.rule_id for f in findings]
    assert "XLS-ERROR-CELL" in rule_ids
    assert "XLS-HARDCODED-OVERRIDE" in rule_ids
    assert "XLS-INCONSISTENT-FORMULA" in rule_ids

    ref_finding = next(f for f in findings if f.rule_id == "XLS-ERROR-CELL" and f.evidence_a.cell == "D7")
    assert "BOQ!D8" in ref_finding.description


def test_msa_vdf_hand_computed_and_fatigue() -> None:
    # Hand-computed MSA:
    # A=1000, r=0.05, n=15, D=0.75, F=3.5
    # ((1.05^15 - 1)/0.05) = 21.57856359...
    # 365 * 21.57856359 * 1000 * 0.75 * 3.5 / 1e6 = 20.674986...
    inputs = MSAInputs(A=1000, r=0.05, n=15, D=0.75, F=3.5)
    msa = compute_msa(inputs)
    assert msa == pytest.approx(20.675, rel=1e-3)

    f_mismatch = diagnose_msa_mismatch(reported_msa=15.0, inputs=inputs, doc="pave.pdf", page=10)
    assert f_mismatch is not None
    assert "Potential differing input(s)" in f_mismatch.description

    # VDF 4th-power law with explicit test standard loads
    # 2 vehicles: one 80 kN single_axle_dual_wheel (std 80 -> ratio^4 = 1)
    #             one 160 kN single_axle_dual_wheel (std 80 -> ratio^4 = 16)
    # Total ESAL = 17, total CV = 2 -> VDF = 8.5
    bins = [
        AxleLoadBin(axle_type="single_axle_dual_wheel", load_kn=80.0, count=1),
        AxleLoadBin(axle_type="single_axle_dual_wheel", load_kn=160.0, count=1),
    ]
    vdf = compute_vdf_from_spectrum(
        bins,
        total_commercial_vehicles=2.0,
        standard_loads_kn={"single_axle_dual_wheel": 80.0},
    )
    assert vdf == pytest.approx(8.5)

    # Default unverified YAML has None -> returns None rather than inventing standards
    assert compute_vdf_from_spectrum(bins, total_commercial_vehicles=2.0) is None

    # Mechanistic design detection
    mech_unit = DocumentUnit(
        doc="pave.pdf",
        file_path="pave.pdf",
        file_type="pdf",
        page=12,
        text="Pavement layer thicknesses checked using IITPAVE mechanistic-empirical analysis.",
        coverage=CoverageRecord(doc="pave.pdf", page=12, type=PageType.NARRATIVE),
    )
    assert uses_mechanistic_design([mech_unit]) is True

    # Cumulative fatigue damage sum check
    fat_findings = check_cumulative_fatigue_damage(
        ratios=[(10.0, 20.0), (15.0, 20.0)],  # sum = 0.5 + 0.75 = 1.25 > 1.0
        reported_sum=0.90,
        doc="pave.pdf",
        page=15,
    )
    fat_rules = {f.rule_id for f in fat_findings}
    assert "FATIGUE-SUM-MISMATCH" in fat_rules
    assert "FATIGUE-EXCEEDS-ONE" in fat_rules


def test_rate_outliers_mad_zscore() -> None:
    unit = DocumentUnit(
        doc="boq.pdf",
        file_path="boq.pdf",
        file_type="pdf",
        page=3,
        page_type=PageType.BOQ,
        tables=[
            ExtractedTable(
                doc="boq.pdf",
                page=3,
                headers=["Item Description", "Rate"],
                rows=[
                    ["Bituminous Concrete (BC)", "5200"],
                    ["Dense Bituminous Macadam (DBM)", "4800"],
                    ["Wet Mix Macadam (WMM)", "4900"],
                    ["Granular Sub-Base (GSB)", "5000"],
                    ["Bituminous Tack Coat", "5100"],
                    ["Bituminous Prime Coat Outlier", "50000"],
                ],
            )
        ],
        coverage=CoverageRecord(doc="boq.pdf", page=3, type=PageType.BOQ),
    )
    findings = audit_rate_outliers([unit])
    assert len(findings) == 1
    assert findings[0].rule_id == "RATE-OUTLIER-MAD"
    assert findings[0].evidence_a.stated_value == 50000.0
