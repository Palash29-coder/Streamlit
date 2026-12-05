from __future__ import annotations

import re
from collections import Counter, defaultdict

import networkx as nx
from openpyxl.utils import column_index_from_string, get_column_letter

from calcaudit.models import (
    CellRecord,
    DocumentUnit,
    EvidencePointer,
    Finding,
    FindingCategory,
    Severity,
)

EXCEL_ERRORS = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!"}

_CELL_REF_RE = re.compile(r"(?:([A-Za-z0-9_ ]+)!)?\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?")


def _expand_formula_refs(formula: str, current_sheet: str) -> list[str]:
    refs: list[str] = []
    for m in _CELL_REF_RE.finditer(formula):
        sheet = (m.group(1) or current_sheet).strip("'")
        c1, r1 = m.group(2), int(m.group(3))
        c2, r2 = m.group(4), int(m.group(5)) if m.group(5) else None
        if c2 and r2:
            col1 = column_index_from_string(c1)
            col2 = column_index_from_string(c2)
            for c in range(min(col1, col2), max(col1, col2) + 1):
                col_ltr = get_column_letter(c)
                for r in range(min(r1, r2), max(r1, r2) + 1):
                    refs.append(f"{sheet}!{col_ltr}{r}")
        else:
            refs.append(f"{sheet}!{c1}{r1}")
    return refs


def _normalize_formula_pattern(formula: str, current_row: int) -> str:
    """Replace row numbers in cell references with relative offsets to detect inconsistent column formulas."""
    def _repl(m: re.Match[str]) -> str:
        sheet_prefix = f"{m.group(1)}!" if m.group(1) else ""
        c1, r1 = m.group(2), int(m.group(3))
        rel1 = r1 - current_row
        if m.group(4) and m.group(5):
            c2, r2 = m.group(4), int(m.group(5))
            rel2 = r2 - current_row
            return f"{sheet_prefix}{c1}[{rel1:+d}]:{c2}[{rel2:+d}]"
        return f"{sheet_prefix}{c1}[{rel1:+d}]"

    return _CELL_REF_RE.sub(_repl, formula.upper())


def build_workbook_graph(units: list[DocumentUnit]) -> tuple[nx.DiGraph, dict[str, CellRecord]]:
    """Build a directed dependency graph (source_cell -> dependent_cell) across XLSX sheets."""
    graph = nx.DiGraph()
    cell_map: dict[str, CellRecord] = {}

    for u in units:
        if u.file_type != "xlsx":
            continue
        for c in u.cells:
            node_id = f"{c.sheet}!{c.cell}"
            cell_map[node_id] = c
            graph.add_node(node_id, doc=u.doc, sheet=c.sheet, cell=c.cell)
            if c.formula:
                for dep in _expand_formula_refs(c.formula, c.sheet):
                    graph.add_edge(dep, node_id)

    return graph, cell_map


def audit_workbook_graph(units: list[DocumentUnit]) -> list[Finding]:
    """Detect Excel error cells, hard-coded overrides in formula columns, and inconsistent formulas."""
    xlsx_units = [u for u in units if u.file_type == "xlsx" and u.cells]
    if not xlsx_units:
        return []

    findings: list[Finding] = []
    # Group by document
    by_doc: dict[str, list[DocumentUnit]] = defaultdict(list)
    for u in xlsx_units:
        by_doc[u.doc].append(u)

    for doc_name, doc_units in by_doc.items():
        graph, cell_map = build_workbook_graph(doc_units)

        # 1. Detect #REF! and other Excel error cells + forward trace
        for node_id, crec in cell_map.items():
            val_str = str(crec.cached_value).strip() if crec.cached_value is not None else ""
            formula_str = crec.formula or ""
            found_err = next((e for e in EXCEL_ERRORS if e in val_str or e in formula_str), None)
            if found_err:
                downstream = sorted(nx.descendants(graph, node_id))
                findings.append(
                    Finding(
                        category=FindingCategory.CALCULATION_ERRORS,
                        engine="calculation.workbook_graph",
                        rule_id="XLS-ERROR-CELL",
                        severity=Severity.CRITICAL,
                        title=f"Spreadsheet Error {found_err} at {node_id}",
                        description=(
                            f"Cell {node_id} contains error '{found_err}'. "
                            f"Forward trace affects {len(downstream)} downstream cell(s): "
                            f"{', '.join(downstream[:10]) if downstream else 'none'}."
                        ),
                        evidence_a=EvidencePointer(
                            doc=doc_name,
                            page=crec.sheet,
                            cell=crec.cell,
                            stated_value=val_str or formula_str,
                            recomputed_value=f"Error {found_err}; {len(downstream)} downstream cell(s) affected",
                            raw_text=f"formula={formula_str} cached={val_str}",
                            confidence=1.0,
                        ),
                        suggested_action=f"Repair broken reference/formula at {node_id} and recalculate downstream cells.",
                        confidence=1.0,
                        verified_rule=True,
                        root_cause_key=f"xls_err:{doc_name}:{node_id}",
                    )
                )

        # 2. Detect hard-coded values inside formula columns & inconsistent column formulas
        for u in doc_units:
            by_col: dict[int, list[CellRecord]] = defaultdict(list)
            for c in u.cells:
                if c.row >= 2:  # skip header row 1
                    by_col[c.col].append(c)

            for col_idx, col_cells in by_col.items():
                formula_cells = [c for c in col_cells if c.formula]
                numeric_literals = [
                    c
                    for c in col_cells
                    if not c.formula and isinstance(c.cached_value, (int, float))
                ]
                if len(formula_cells) >= 3:
                    # Hard-coded override check
                    for lit in numeric_literals:
                        node_id = f"{lit.sheet}!{lit.cell}"
                        downstream = sorted(nx.descendants(graph, node_id))
                        findings.append(
                            Finding(
                                category=FindingCategory.CALCULATION_ERRORS,
                                engine="calculation.workbook_graph",
                                rule_id="XLS-HARDCODED-OVERRIDE",
                                severity=Severity.MAJOR,
                                title=f"Hard-Coded Value in Formula Column at {node_id}",
                                description=(
                                    f"Cell {node_id} has hard-coded numeric value {lit.cached_value} "
                                    f"inside a column with {len(formula_cells)} formula cells. "
                                    f"Affects {len(downstream)} downstream cell(s)."
                                ),
                                evidence_a=EvidencePointer(
                                    doc=doc_name,
                                    page=lit.sheet,
                                    cell=lit.cell,
                                    stated_value=lit.cached_value,
                                    recomputed_value="Expected formula matching column pattern",
                                    raw_text=f"hardcoded={lit.cached_value}",
                                    confidence=1.0,
                                ),
                                evidence_b=EvidencePointer(
                                    doc=doc_name,
                                    page=formula_cells[0].sheet,
                                    cell=formula_cells[0].cell,
                                    stated_value=formula_cells[0].formula,
                                    raw_text=f"Peer formula cell {formula_cells[0].cell}: {formula_cells[0].formula}",
                                    confidence=1.0,
                                ),
                                suggested_action=f"Replace hard-coded value at {node_id} with the column formula.",
                                confidence=1.0,
                                verified_rule=True,
                                root_cause_key=f"xls_hardcode:{doc_name}:{node_id}",
                            )
                        )

                    # Inconsistent formula pattern check
                    patterns = {
                        c.cell: _normalize_formula_pattern(c.formula, c.row)
                        for c in formula_cells
                        if c.formula
                    }
                    counts = Counter(patterns.values())
                    dominant_pat, dominant_cnt = counts.most_common(1)[0]
                    if dominant_cnt >= 3 and len(counts) > 1:
                        example_dom = next(c for c in formula_cells if patterns[c.cell] == dominant_pat)
                        for c in formula_cells:
                            if patterns[c.cell] != dominant_pat:
                                node_id = f"{c.sheet}!{c.cell}"
                                findings.append(
                                    Finding(
                                        category=FindingCategory.CALCULATION_ERRORS,
                                        engine="calculation.workbook_graph",
                                        rule_id="XLS-INCONSISTENT-FORMULA",
                                        severity=Severity.MAJOR,
                                        title=f"Inconsistent Column Formula at {node_id}",
                                        description=(
                                            f"Formula '{c.formula}' at {node_id} deviates from the "
                                            f"dominant column pattern (e.g. '{example_dom.formula}' at {example_dom.cell})."
                                        ),
                                        evidence_a=EvidencePointer(
                                            doc=doc_name,
                                            page=c.sheet,
                                            cell=c.cell,
                                            stated_value=c.formula,
                                            recomputed_value=f"Dominant pattern: {dominant_pat}",
                                            raw_text=f"{c.cell}: {c.formula}",
                                            confidence=1.0,
                                        ),
                                        evidence_b=EvidencePointer(
                                            doc=doc_name,
                                            page=example_dom.sheet,
                                            cell=example_dom.cell,
                                            stated_value=example_dom.formula,
                                            raw_text=f"{example_dom.cell}: {example_dom.formula}",
                                            confidence=1.0,
                                        ),
                                        suggested_action=f"Align formula at {node_id} with column pattern.",
                                        confidence=1.0,
                                        verified_rule=True,
                                        root_cause_key=f"xls_inconsistent:{doc_name}:{node_id}",
                                    )
                                )

    return findings
