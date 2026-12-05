from __future__ import annotations

import re
from typing import Any

from calcaudit.graph.chainage import parse_chainage_to_m
from calcaudit.graph.entity_resolution import EntityCandidate, EntityResolver
from calcaudit.models import DocumentUnit, Fact

_PROJECT_LEN_RE = re.compile(
    r"(?:project\s*length|total\s*length|design\s*length)\s*(?:is|:|=|-)?\s*(\d+(?:\.\d+)?)\s*(km|m)\b",
    re.IGNORECASE,
)
_DESIGN_LIFE_RE = re.compile(
    r"(?:design\s*life|design\s*period)\s*(?:is|:|=|-)?\s*(\d+(?:\.\d+)?)\s*(years?|yrs?)\b",
    re.IGNORECASE,
)
_DESIGN_SPEED_RE = re.compile(
    r"(?:design\s*speed)\s*(?:is|:|=|-)?\s*(\d+(?:\.\d+)?)\s*(kmph|km/h)\b",
    re.IGNORECASE,
)
_LANES_RE = re.compile(
    r"\b(\d+)\s*-?\s*lane\b",
    re.IGNORECASE,
)
_TRAFFIC_MSA_RE = re.compile(
    r"(?:design\s*traffic|cumulative\s*msa|msa)\s*(?:is|:|=|-)?\s*(\d+(?:\.\d+)?)\s*msa\b",
    re.IGNORECASE,
)
_CBR_RE = re.compile(
    r"(?:design\s*cbr|subgrade\s*cbr|cbr)\s*(?:is|:|=|-)?\s*(\d+(?:\.\d+)?)\s*%?",
    re.IGNORECASE,
)
_STRUCTURE_LINE_RE = re.compile(
    r"\b(major\s*bridge|minor\s*bridge|flyover|rob|rub|vup|box\s*culvert|pipe\s*culvert|culvert|toll\s*plaza)\b"
    r"[^\n]{0,60}?(?:at|ch\.?|chainage|km)?\s*(\d{1,4}\s*[+/]\s*\d{1,3}|\d{1,4}\.\d{3})",
    re.IGNORECASE,
)


def _find_bbox_for_substring(unit: DocumentUnit, substring: str) -> list[float] | None:
    if not unit.word_boxes or not substring:
        return None
    tokens = [t.lower() for t in substring.split() if t.strip()]
    if not tokens:
        return None
    first_tok = tokens[0]
    for wb in unit.word_boxes:
        if first_tok in wb["text"].lower():
            return [wb["x0"], wb["y0"], wb["x1"], wb["y1"]]
    return None


def extract_facts_from_unit(
    unit: DocumentUnit,
    resolver: EntityResolver,
) -> list[Fact]:
    """Deterministically extract provenance-tracked Facts from a DocumentUnit."""
    facts: list[Fact] = []
    text = f"{unit.text}\n{unit.notes}".strip()
    conf = unit.coverage.extraction_confidence

    project_ent = resolver.resolve(EntityCandidate(name="Project_Main", entity_type="project"))

    patterns: list[tuple[str, re.Pattern[str], str | None]] = [
        ("project_length", _PROJECT_LEN_RE, None),
        ("design_life", _DESIGN_LIFE_RE, "years"),
        ("design_speed", _DESIGN_SPEED_RE, "kmph"),
        ("lane_configuration", _LANES_RE, "lanes"),
        ("design_traffic_msa", _TRAFFIC_MSA_RE, "MSA"),
        ("subgrade_cbr", _CBR_RE, "%"),
    ]

    for attr, pat, default_unit in patterns:
        for m in pat.finditer(text):
            val = float(m.group(1))
            unit_str = m.group(2) if m.lastindex and m.lastindex >= 2 and default_unit is None else default_unit
            facts.append(
                Fact(
                    entity_id=project_ent.id,
                    attribute=attr,
                    value=val,
                    unit=unit_str,
                    doc=unit.doc,
                    page=unit.page,
                    bbox=_find_bbox_for_substring(unit, m.group(0)),
                    confidence=conf,
                    raw_text=m.group(0),
                    extractor="regex_narrative",
                )
            )

    # Extract structure mentions with chainage
    for m in _STRUCTURE_LINE_RE.finditer(text):
        stype = m.group(1)
        ch_str = m.group(2)
        ch_m = parse_chainage_to_m(ch_str)
        ent = resolver.resolve(
            EntityCandidate(name=f"{stype} at {ch_str}", entity_type=stype, chainage_m=ch_m)
        )
        facts.append(
            Fact(
                entity_id=ent.id,
                attribute="chainage",
                value=ch_m,
                unit="m",
                doc=unit.doc,
                page=unit.page,
                bbox=_find_bbox_for_substring(unit, ch_str),
                confidence=conf,
                raw_text=m.group(0),
                extractor="regex_structure",
            )
        )

    # Extract table-based structure attributes
    for tbl in unit.tables:
        headers_l = [h.lower() for h in tbl.headers]
        ch_idx = next((i for i, h in enumerate(headers_l) if "chainage" in h or h == "ch"), None)
        type_idx = next((i for i, h in enumerate(headers_l) if "structure" in h or "type" in h or "item" in h), None)
        span_idx = next((i for i, h in enumerate(headers_l) if "span" in h or "length" in h or "width" in h), None)

        if ch_idx is not None:
            for row in tbl.rows:
                if ch_idx >= len(row):
                    continue
                ch_m = parse_chainage_to_m(row[ch_idx])
                if ch_m is None:
                    continue
                stype = row[type_idx] if (type_idx is not None and type_idx < len(row)) else "structure"
                ent = resolver.resolve(
                    EntityCandidate(name=f"{stype} {row[ch_idx]}", entity_type=stype, chainage_m=ch_m)
                )
                facts.append(
                    Fact(
                        entity_id=ent.id,
                        attribute="chainage",
                        value=ch_m,
                        unit="m",
                        doc=unit.doc,
                        page=unit.page,
                        confidence=conf,
                        raw_text=" | ".join(row),
                        extractor="table_extractor",
                    )
                )
                if span_idx is not None and span_idx < len(row):
                    num_m = re.search(r"(\d+(?:\.\d+)?)", row[span_idx])
                    if num_m:
                        facts.append(
                            Fact(
                                entity_id=ent.id,
                                attribute=headers_l[span_idx],
                                value=float(num_m.group(1)),
                                unit="m",
                                doc=unit.doc,
                                page=unit.page,
                                confidence=conf,
                                raw_text=f"{tbl.headers[span_idx]}: {row[span_idx]}",
                                extractor="table_extractor",
                            )
                        )

    return facts
