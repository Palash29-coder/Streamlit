from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from calcaudit.graph.chainage import parse_chainage_to_m
from calcaudit.graph.fact_store import FactStore
from calcaudit.models import (
    DocumentUnit,
    EvidencePointer,
    Finding,
    FindingCategory,
    PageType,
    Severity,
)


def load_completeness_checklist(yaml_path: str | Path | None = None) -> dict[str, Any]:
    path = (
        Path(yaml_path)
        if yaml_path
        else Path(__file__).resolve().parents[1] / "rules" / "completeness_checklist.yaml"
    )
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def audit_completeness(
    units: list[DocumentUnit],
    fact_store: FactStore,
    checklist_path: str | Path | None = None,
) -> list[Finding]:
    """Check required DPR sections, mandatory structure attributes, and bidirectional orphan structures."""
    cfg = load_completeness_checklist(checklist_path)
    findings: list[Finding] = []
    if not units:
        return findings

    ref_doc = units[0].doc
    ref_page = units[0].page
    combined_text = "\n".join(f"{u.text} {u.notes}".lower() for u in units)

    # 1. Required DPR sections
    for sec in cfg.get("required_sections", []):
        kws = [k.lower() for k in sec.get("keywords", [])]
        if kws and not any(k in combined_text for k in kws):
            findings.append(
                Finding(
                    category=FindingCategory.MISSING_INFORMATION,
                    engine="completeness",
                    rule_id=sec["id"],
                    severity=Severity.MAJOR,
                    title=f"Missing DPR Section: {sec['name']}",
                    description=(
                        f"Required DPR section '{sec['name']}' was not detected across "
                        f"{len(units)} ingested unit(s) (searched keywords: {', '.join(kws)})."
                    ),
                    evidence_a=EvidencePointer(
                        doc=ref_doc,
                        page=ref_page,
                        stated_value="0 matching sections",
                        recomputed_value=f"Expected section: {sec['name']}",
                        raw_text=f"Checked {len(units)} document units",
                        confidence=1.0,
                    ),
                    suggested_action=f"Include or verify the '{sec['name']}' section in the DPR package.",
                    confidence=1.0,
                    verified_rule=True,
                    root_cause_key=f"missing_sec:{sec['id']}",
                )
            )

    # 2. Per-structure mandatory attributes
    mandatory_map: dict[str, list[str]] = cfg.get("structure_mandatory_attributes", {})
    grouped = fact_store.group_by_entity_attribute()
    for ent in fact_store.entities:
        req_attrs = mandatory_map.get(ent.type, [])
        for attr in req_attrs:
            has_attr = (ent.id, attr) in grouped or (
                attr == "chainage" and ent.canonical_chainage_m is not None
            )
            if not has_attr:
                findings.append(
                    Finding(
                        category=FindingCategory.MISSING_INFORMATION,
                        engine="completeness",
                        rule_id="COMP-ATTR-MISSING",
                        severity=Severity.MAJOR,
                        title=f"Missing Mandatory Attribute '{attr}' for {ent.type}",
                        description=(
                            f"Structure '{ent.aliases[0] if ent.aliases else ent.id}' ({ent.type}) "
                            f"is missing mandatory attribute '{attr}'."
                        ),
                        evidence_a=EvidencePointer(
                            doc=ref_doc,
                            page=ref_page,
                            stated_value="missing",
                            recomputed_value=f"Required attribute '{attr}' for {ent.type}",
                            raw_text=f"Entity aliases: {ent.aliases}",
                            confidence=1.0,
                        ),
                        suggested_action=f"Supply '{attr}' for {ent.aliases[0] if ent.aliases else ent.id}.",
                        confidence=1.0,
                        verified_rule=True,
                        root_cause_key=f"missing_attr:{ent.id}:{attr}",
                    )
                )

    # 3. Bidirectional orphan check: Drawing list vs Technical Schedule vs BOQ
    drawing_structs: dict[str, tuple[str, int | str, str]] = {}
    schedule_structs: dict[str, tuple[str, int | str, str]] = {}
    boq_structs: dict[str, tuple[str, int | str, str]] = {}

    for u in units:
        for tbl in u.tables:
            headers_l = [h.lower() for h in tbl.headers]
            ch_idx = next((i for i, h in enumerate(headers_l) if "chainage" in h or h == "ch"), None)
            if ch_idx is None:
                continue
            for row in tbl.rows:
                if ch_idx >= len(row):
                    continue
                ch_m = parse_chainage_to_m(row[ch_idx])
                if ch_m is None:
                    continue
                key = f"{round(ch_m)}m"
                ptr = (u.doc, u.page, " | ".join(row))
                if u.page_type in (PageType.DRAWING, PageType.TITLE_BLOCK) or any("drg" in h or "drawing" in h for h in headers_l):
                    drawing_structs[key] = ptr
                elif u.page_type in (PageType.BOQ, PageType.COST_SUMMARY):
                    boq_structs[key] = ptr
                else:
                    schedule_structs[key] = ptr

    if drawing_structs and schedule_structs:
        for key, (doc, page, raw) in drawing_structs.items():
            if key not in schedule_structs:
                findings.append(
                    Finding(
                        category=FindingCategory.MISSING_INFORMATION,
                        engine="completeness",
                        rule_id="ORPHAN-DRG-VS-SCHED",
                        severity=Severity.MAJOR,
                        title=f"Orphan Drawing Structure at {key}",
                        description=(
                            f"Structure at chainage {key} appears in drawing list ({doc} p.{page}) "
                            "but is absent from the technical schedule."
                        ),
                        evidence_a=EvidencePointer(
                            doc=doc,
                            page=page,
                            stated_value=key,
                            recomputed_value="0 matches in technical schedule",
                            raw_text=raw,
                            confidence=1.0,
                        ),
                        suggested_action="Add the structure to the technical schedule or remove obsolete drawing.",
                        confidence=1.0,
                        verified_rule=True,
                        root_cause_key=f"orphan_drg:{key}",
                    )
                )
        for key, (doc, page, raw) in schedule_structs.items():
            if key not in drawing_structs:
                findings.append(
                    Finding(
                        category=FindingCategory.MISSING_INFORMATION,
                        engine="completeness",
                        rule_id="ORPHAN-SCHED-VS-DRG",
                        severity=Severity.MAJOR,
                        title=f"Orphan Schedule Structure at {key}",
                        description=(
                            f"Structure at chainage {key} appears in technical schedule ({doc} p.{page}) "
                            "but is absent from the drawing list."
                        ),
                        evidence_a=EvidencePointer(
                            doc=doc,
                            page=page,
                            stated_value=key,
                            recomputed_value="0 matches in drawing list",
                            raw_text=raw,
                            confidence=1.0,
                        ),
                        suggested_action="Provide a corresponding GAD/drawing entry for this structure.",
                        confidence=1.0,
                        verified_rule=True,
                        root_cause_key=f"orphan_sched:{key}",
                    )
                )

    return findings
