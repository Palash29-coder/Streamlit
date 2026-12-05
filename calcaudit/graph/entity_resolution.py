from __future__ import annotations

import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from calcaudit.extract.llm_adapter import LLMAdapter, LocalStubLLMAdapter
from calcaudit.models import Entity

_TYPE_NUM_RE = re.compile(
    r"\b(major\s*bridge|minor\s*bridge|mjb|mnb|flyover|rob|rub|vup|lvup|cup|"
    r"box\s*culvert|pipe\s*culvert|slab\s*culvert|culvert|junction|toll\s*plaza|"
    r"trial\s*pit|pavement\s*section)\s*(?:no\.?|#|-|\s)*(\d+[a-z]?)\b",
    re.IGNORECASE,
)

_TYPE_ALIASES = {
    "mjb": "bridge",
    "major bridge": "bridge",
    "mnb": "bridge",
    "minor bridge": "bridge",
    "bridge": "bridge",
    "flyover": "flyover",
    "rob": "flyover",
    "rub": "flyover",
    "vup": "flyover",
    "lvup": "flyover",
    "cup": "culvert",
    "box culvert": "culvert",
    "pipe culvert": "culvert",
    "slab culvert": "culvert",
    "culvert": "culvert",
    "junction": "junction",
    "toll plaza": "toll_plaza",
    "trial pit": "trial_pit",
    "pavement section": "pavement_section",
}


def canonicalize_structure_type(raw_type: str) -> str:
    norm = re.sub(r"\s+", " ", raw_type.strip().lower())
    return _TYPE_ALIASES.get(norm, norm.replace(" ", "_"))


def extract_type_and_number(name: str) -> tuple[str, str] | None:
    m = _TYPE_NUM_RE.search(name)
    if not m:
        return None
    return canonicalize_structure_type(m.group(1)), m.group(2).lower()


@dataclass
class EntityCandidate:
    name: str
    entity_type: str
    chainage_m: float | None = None


class EntityResolver:
    """4-tier entity resolution:
    Tier 1: Normalised chainage within tolerance (+ compatible type)
    Tier 2: Structure type + number
    Tier 3: Fuzzy name via rapidfuzz (with optional LLM tie-breaker)
    Tier 4: Unresolved -> new Entity with uncertainty_flag=True
    """

    def __init__(
        self,
        chainage_tolerance_m: float = 25.0,
        fuzzy_threshold: float = 85.0,
        llm_adapter: LLMAdapter | None = None,
    ) -> None:
        self.chainage_tolerance_m = chainage_tolerance_m
        self.fuzzy_threshold = fuzzy_threshold
        self.llm = llm_adapter or LocalStubLLMAdapter()
        self.entities: list[Entity] = []

    def resolve(self, candidate: EntityCandidate) -> Entity:
        cand_type = canonicalize_structure_type(candidate.entity_type)

        # Tier 1: Normalised chainage within tolerance
        if candidate.chainage_m is not None:
            for ent in self.entities:
                if ent.canonical_chainage_m is not None and ent.type == cand_type:
                    if abs(ent.canonical_chainage_m - candidate.chainage_m) <= self.chainage_tolerance_m:
                        if candidate.name not in ent.aliases:
                            ent.aliases.append(candidate.name)
                        return ent

        # Tier 2: Structure type + number
        cand_tn = extract_type_and_number(candidate.name)
        if cand_tn is not None:
            for ent in self.entities:
                for alias in ent.aliases:
                    ent_tn = extract_type_and_number(alias)
                    if ent_tn == cand_tn:
                        if candidate.name not in ent.aliases:
                            ent.aliases.append(candidate.name)
                        return ent

        # Tier 3: Fuzzy name via rapidfuzz + optional LLM tie-breaker
        scored: list[tuple[float, Entity]] = []
        for ent in self.entities:
            if ent.type != cand_type and cand_type != "unknown":
                continue
            best_alias_score = max(
                (fuzz.token_sort_ratio(candidate.name, a) for a in ent.aliases),
                default=0.0,
            )
            if best_alias_score >= self.fuzzy_threshold:
                scored.append((best_alias_score, ent))

        if len(scored) == 1:
            ent = scored[0][1]
            if candidate.name not in ent.aliases:
                ent.aliases.append(candidate.name)
            return ent
        elif len(scored) > 1:
            scored.sort(key=lambda x: x[0], reverse=True)
            top_score = scored[0][0]
            close_ties = [e for s, e in scored if top_score - s <= 3.0]
            if len(close_ties) > 1 and self.llm.is_configured:
                choice_names = [e.aliases[0] for e in close_ties if e.aliases]
                picked = self.llm.normalize_entity_name(candidate.name, choice_names)
                if picked:
                    for e in close_ties:
                        if picked in e.aliases:
                            if candidate.name not in e.aliases:
                                e.aliases.append(candidate.name)
                            return e
            ent = scored[0][1]
            if candidate.name not in ent.aliases:
                ent.aliases.append(candidate.name)
            return ent

        # Tier 4: Unresolved -> create new entity; flag uncertainty if no chainage and no number
        if candidate.chainage_m is not None:
            tier = "tier_1_chainage"
            uncertain = False
        elif cand_tn is not None:
            tier = "tier_2_type_number"
            uncertain = False
        else:
            tier = "tier_4_unresolved"
            uncertain = True

        new_ent = Entity(
            type=cand_type,
            canonical_chainage_m=candidate.chainage_m,
            aliases=[candidate.name],
            resolution_tier=tier,
            uncertainty_flag=uncertain,
        )
        self.entities.append(new_ent)
        return new_ent
