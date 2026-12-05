from __future__ import annotations

import re
from dataclasses import dataclass

from calcaudit.models import DocumentUnit, EvidencePointer, Finding, FindingCategory, Severity

# Matches formats like:
#   "140+940", "Km 140+940", "Ch. 140+940", "140.940", "km 140/940", "0+000"
_PLUS_SLASH_RE = re.compile(
    r"(?:(?:km|ch\.?|chainage)\s*)?(\d{1,4})\s*[+/]\s*(\d{1,3}(?:\.\d+)?)\b",
    re.IGNORECASE,
)
_KM_DECIMAL_RE = re.compile(
    r"(?:(?:km|ch\.?|chainage)\s*)?(\d{1,4})\.(\d{3})\b",
    re.IGNORECASE,
)
_PLAIN_METRE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:m|metres|meters)?\s*$", re.IGNORECASE)


def parse_chainage_to_m(raw: str | float | int) -> float | None:
    """Parse highway chainage formats ('140+940', '140.940', 'km 140/940') to metres."""
    if isinstance(raw, (int, float)):
        # Numeric values in km (e.g. 140.940) vs metres: caller should specify,
        # but float with <= 4 integer digits is ambiguous; treat >= 1000 as metres if int?
        # Safer: convert float as km * 1000 only if < 1000, else metres.
        val = float(raw)
        return val * 1000.0 if val < 1000.0 else val

    text = str(raw).strip()
    if not text:
        return None

    m = _PLUS_SLASH_RE.search(text)
    if m:
        km = int(m.group(1))
        metres = float(m.group(2))
        return km * 1000.0 + metres

    m = _KM_DECIMAL_RE.search(text)
    if m:
        km = int(m.group(1))
        frac_str = m.group(2)
        return km * 1000.0 + float(frac_str)

    m = _PLAIN_METRE_RE.match(text)
    if m:
        return float(m.group(1))

    return None


@dataclass(frozen=True)
class ChainageEquationPoint:
    existing_m: float
    design_m: float
    doc: str = ""
    page: int | str = 1


class ChainageEquationMapper:
    """Piecewise linear Existing <-> Design chainage mapper."""

    def __init__(self, points: list[ChainageEquationPoint]) -> None:
        if len(points) < 2:
            raise ValueError("At least 2 equation points are required for piecewise linear mapping.")
        self.points_by_existing = sorted(points, key=lambda p: p.existing_m)
        self.points_by_design = sorted(points, key=lambda p: p.design_m)

    @staticmethod
    def _interp(x: float, xs: list[float], ys: list[float]) -> float:
        if x <= xs[0]:
            dx = xs[1] - xs[0]
            slope = (ys[1] - ys[0]) / dx if dx != 0 else 1.0
            return ys[0] + slope * (x - xs[0])
        if x >= xs[-1]:
            dx = xs[-1] - xs[-2]
            slope = (ys[-1] - ys[-2]) / dx if dx != 0 else 1.0
            return ys[-1] + slope * (x - xs[-1])
        for i in range(len(xs) - 1):
            if xs[i] <= x <= xs[i + 1]:
                dx = xs[i + 1] - xs[i]
                if dx == 0:
                    return ys[i]
                t = (x - xs[i]) / dx
                return ys[i] + t * (ys[i + 1] - ys[i])
        return x

    def existing_to_design(self, existing_m: float) -> float:
        xs = [p.existing_m for p in self.points_by_existing]
        ys = [p.design_m for p in self.points_by_existing]
        return self._interp(existing_m, xs, ys)

    def design_to_existing(self, design_m: float) -> float:
        xs = [p.design_m for p in self.points_by_design]
        ys = [p.existing_m for p in self.points_by_design]
        return self._interp(design_m, xs, ys)


def extract_chainage_equation_table(
    units: list[DocumentUnit],
) -> tuple[ChainageEquationMapper | None, Finding | None]:
    """Scan ingested tables for an Existing <-> Design chainage equation table.

    If none is found, do NOT guess; emit an Alignment Uncertainty advisory note.
    """
    points: list[ChainageEquationPoint] = []
    for u in units:
        for tbl in u.tables:
            headers_lower = [h.lower() for h in tbl.headers]
            existing_col = next(
                (i for i, h in enumerate(headers_lower) if "existing" in h and "ch" in h or "existing chainage" in h),
                None,
            )
            design_col = next(
                (i for i, h in enumerate(headers_lower) if "design" in h and "ch" in h or "design chainage" in h),
                None,
            )
            if existing_col is not None and design_col is not None:
                for row in tbl.rows:
                    if existing_col < len(row) and design_col < len(row):
                        ex_m = parse_chainage_to_m(row[existing_col])
                        des_m = parse_chainage_to_m(row[design_col])
                        if ex_m is not None and des_m is not None:
                            points.append(
                                ChainageEquationPoint(
                                    existing_m=ex_m,
                                    design_m=des_m,
                                    doc=u.doc,
                                    page=u.page,
                                )
                            )

    if len(points) >= 2:
        return ChainageEquationMapper(points), None

    # No table found -> emit Alignment Uncertainty note (never guess)
    ref_doc = units[0].doc if units else "project_folder"
    ref_page = units[0].page if units else 1
    note = Finding(
        category=FindingCategory.MISSING_INFORMATION,
        engine="chainage",
        rule_id="CHN-001",
        severity=Severity.ADVISORY,
        title="Alignment Uncertainty: No Chainage Equation Table Found",
        description=(
            "No Existing-to-Design chainage equation table was found in the ingested DPR units. "
            "Chainage comparisons across existing and design alignments cannot be interpolated."
        ),
        evidence_a=EvidencePointer(
            doc=ref_doc,
            page=ref_page,
            stated_value="missing_chainage_equation_table",
            recomputed_value="0_equation_points_found",
            raw_text="Scanned all ingested tables for Existing/Design chainage columns",
            confidence=1.0,
        ),
        suggested_action="Provide an Existing vs. Design chainage equation table or confirm single-alignment chainage.",
        confidence=1.0,
        verified_rule=True,
        needs_human_check=False,
    )
    return None, note
