from __future__ import annotations

from collections import defaultdict

from calcaudit.extract.text_extractors import extract_facts_from_unit
from calcaudit.graph.entity_resolution import EntityResolver
from calcaudit.models import DocumentUnit, Entity, Fact


class FactStore:
    """In-memory graph of extracted Facts and resolved Entities."""

    def __init__(self, resolver: EntityResolver | None = None) -> None:
        self.resolver = resolver or EntityResolver()
        self.facts: list[Fact] = []

    def add_fact(self, fact: Fact) -> None:
        self.facts.append(fact)

    def ingest_units(self, units: list[DocumentUnit]) -> list[Fact]:
        extracted: list[Fact] = []
        for u in units:
            unit_facts = extract_facts_from_unit(u, self.resolver)
            self.facts.extend(unit_facts)
            extracted.extend(unit_facts)
        return extracted

    @property
    def entities(self) -> list[Entity]:
        return self.resolver.entities

    def group_by_entity_attribute(self) -> dict[tuple[str, str], list[Fact]]:
        grouped: dict[tuple[str, str], list[Fact]] = defaultdict(list)
        for f in self.facts:
            eid = f.entity_id or "global"
            grouped[(eid, f.attribute)].append(f)
        return dict(grouped)
