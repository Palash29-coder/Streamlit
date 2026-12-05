from __future__ import annotations

import pytest

from calcaudit.graph.chainage import (
    ChainageEquationMapper,
    ChainageEquationPoint,
    extract_chainage_equation_table,
    parse_chainage_to_m,
)
from calcaudit.graph.entity_resolution import EntityCandidate, EntityResolver
from calcaudit.models import CoverageRecord, DocumentUnit, ExtractedTable, PageType


def test_parse_chainage_formats() -> None:
    assert parse_chainage_to_m("140+940") == 140940.0
    assert parse_chainage_to_m("140.940") == 140940.0
    assert parse_chainage_to_m("km 140/940") == 140940.0
    assert parse_chainage_to_m("Ch. 0+250") == 250.0
    assert parse_chainage_to_m("invalid") is None


def test_chainage_equation_mapping_and_missing_table_note() -> None:
    points = [
        ChainageEquationPoint(existing_m=10000.0, design_m=10000.0),
        ChainageEquationPoint(existing_m=11000.0, design_m=10900.0),
        ChainageEquationPoint(existing_m=12000.0, design_m=11950.0),
    ]
    mapper = ChainageEquationMapper(points)
    assert mapper.existing_to_design(10500.0) == pytest.approx(10450.0)
    assert mapper.design_to_existing(10450.0) == pytest.approx(10500.0)
    assert mapper.existing_to_design(11500.0) == pytest.approx(11425.0)

    # Without equation table -> Alignment Uncertainty note
    u_plain = DocumentUnit(
        doc="main.pdf",
        file_path="main.pdf",
        file_type="pdf",
        page=1,
        text="No equation table here",
        coverage=CoverageRecord(doc="main.pdf", page=1, type=PageType.NARRATIVE),
    )
    mapper_none, note = extract_chainage_equation_table([u_plain])
    assert mapper_none is None
    assert note is not None
    assert "Alignment Uncertainty" in note.title

    # With equation table -> returns mapper and no note
    u_eq = DocumentUnit(
        doc="align.pdf",
        file_path="align.pdf",
        file_type="pdf",
        page=2,
        tables=[
            ExtractedTable(
                doc="align.pdf",
                page=2,
                headers=["Existing Chainage", "Design Chainage"],
                rows=[["10+000", "10+000"], ["11+000", "10+900"]],
            )
        ],
        coverage=CoverageRecord(doc="align.pdf", page=2, type=PageType.TABLE),
    )
    mapper_found, note_none = extract_chainage_equation_table([u_eq])
    assert mapper_found is not None
    assert note_none is None
    assert mapper_found.existing_to_design(10500.0) == pytest.approx(10450.0)


def test_entity_resolution_four_tiers() -> None:
    resolver = EntityResolver(chainage_tolerance_m=25.0)

    # Tier 1: chainage within tolerance
    e1 = resolver.resolve(EntityCandidate(name="Major Bridge No. 2", entity_type="Major Bridge", chainage_m=140940.0))
    e2 = resolver.resolve(EntityCandidate(name="MJB at Km 140+955", entity_type="bridge", chainage_m=140955.0))
    assert e1.id == e2.id

    # Tier 2: structure type + number (no chainage)
    e3 = resolver.resolve(EntityCandidate(name="Major Bridge 2", entity_type="bridge", chainage_m=None))
    assert e3.id == e1.id

    # Tier 3: fuzzy name
    e4 = resolver.resolve(EntityCandidate(name="Narmada Toll Plaza", entity_type="toll_plaza", chainage_m=50000.0))
    e5 = resolver.resolve(EntityCandidate(name="Toll Plaza Narmada", entity_type="toll_plaza", chainage_m=None))
    assert e4.id == e5.id

    # Tier 4: unresolved -> uncertainty_flag=True
    e6 = resolver.resolve(EntityCandidate(name="Unknown Junction Alpha", entity_type="junction", chainage_m=None))
    assert e6.uncertainty_flag is True
    assert e6.resolution_tier == "tier_4_unresolved"
