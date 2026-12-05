from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator


class FindingCategory(str, Enum):
    MISSING_INFORMATION = "missing_information"
    CONFLICTING_INFORMATION = "conflicting_information"
    TECHNICAL_VIOLATIONS = "technical_violations"
    CALCULATION_ERRORS = "calculation_errors"
    INTEGRITY_CONTAMINATION = "integrity_contamination"


class Severity(str, Enum):
    CRITICAL = "Critical"
    MAJOR = "Major"
    MINOR = "Minor"
    ADVISORY = "Advisory"


class ReviewStatus(str, Enum):
    PENDING = "Pending"
    ACCEPTED = "Accepted"
    REJECTED = "Rejected"
    NEEDS_INFO = "NeedsInfo"


class PageType(str, Enum):
    NARRATIVE = "narrative"
    TABLE = "table"
    BOQ = "boq"
    DRAWING = "drawing"
    SURVEY = "survey"
    COST_SUMMARY = "cost_summary"
    TITLE_BLOCK = "title_block"
    UNKNOWN = "unknown"


class OCRStatus(str, Enum):
    NOT_NEEDED = "not_needed"
    COMPLETED = "completed"
    SKIPPED_NO_BACKEND = "skipped_no_backend"
    FAILED = "failed"


class Fact(BaseModel):
    id: str = Field(default_factory=lambda: f"fact_{uuid4().hex[:12]}")
    entity_id: str | None = None
    attribute: str
    value: Any
    unit: str | None = None
    doc: str
    page: int | str = 1
    cell: str | None = None
    bbox: list[float] | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    raw_text: str = ""
    extractor: str = "deterministic"


class Entity(BaseModel):
    id: str = Field(default_factory=lambda: f"ent_{uuid4().hex[:12]}")
    type: str
    canonical_chainage_m: float | None = None
    aliases: list[str] = Field(default_factory=list)
    resolution_tier: str | None = None
    uncertainty_flag: bool = False


class EvidencePointer(BaseModel):
    doc: str
    page: int | str = 1
    cell: str | None = None
    bbox: list[float] | None = None
    stated_value: Any = None
    recomputed_value: Any = None
    raw_text: str = ""
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class Finding(BaseModel):
    id: str = Field(default_factory=lambda: f"fnd_{uuid4().hex[:12]}")
    category: FindingCategory
    engine: str
    rule_id: str
    severity: Severity
    title: str
    description: str
    evidence_a: EvidencePointer
    evidence_b: EvidencePointer | None = None
    suggested_action: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    priority_score: float = 0.0
    verified_rule: bool = False
    status: ReviewStatus = ReviewStatus.PENDING
    reviewer_note: str | None = None
    needs_human_check: bool = False
    root_cause_key: str | None = None

    @model_validator(mode="after")
    def _enforce_provenance_and_honesty_gates(self) -> Finding:
        # Principle 2: A finding without two verifiable evidence pointers
        # (or one pointer plus a recomputation) must not be emitted.
        has_two_pointers = self.evidence_b is not None
        has_recomputation = self.evidence_a.recomputed_value is not None
        if not (has_two_pointers or has_recomputation):
            raise ValueError(
                "Finding must have two evidence pointers (evidence_a and evidence_b) "
                "or one pointer with a recomputed_value."
            )

        # Principle 3: Low-confidence extraction (< 0.85) can only produce
        # "Needs Human Check" items, never Critical findings.
        min_conf = min(
            self.confidence,
            self.evidence_a.confidence,
            self.evidence_b.confidence if self.evidence_b else 1.0,
        )
        if min_conf < 0.85:
            self.needs_human_check = True
            if self.severity == Severity.CRITICAL:
                self.severity = Severity.ADVISORY

        # Principle 4 (Honesty Rule): Unverified rules run in advisory mode
        # and cannot emit Critical.
        if not self.verified_rule and self.severity == Severity.CRITICAL:
            self.severity = Severity.ADVISORY

        return self


class CoverageRecord(BaseModel):
    doc: str
    page: int | str
    type: PageType = PageType.UNKNOWN
    engines_run: list[str] = Field(default_factory=list)
    extraction_confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    ocr_status: OCRStatus = OCRStatus.NOT_NEEDED
    flags: list[str] = Field(default_factory=list)


class ExtractedTable(BaseModel):
    doc: str
    page: int | str
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    bbox: list[float] | None = None


class CellRecord(BaseModel):
    sheet: str
    cell: str
    row: int
    col: int
    formula: str | None = None
    cached_value: Any = None
    data_type: str | None = None


class DocumentUnit(BaseModel):
    doc: str
    file_path: str
    file_type: str  # pdf, xlsx, pptx, docx
    page: int | str
    page_type: PageType = PageType.UNKNOWN
    text: str = ""
    tables: list[ExtractedTable] = Field(default_factory=list)
    cells: list[CellRecord] = Field(default_factory=list)
    notes: str = ""
    word_boxes: list[dict[str, Any]] = Field(default_factory=list)
    coverage: CoverageRecord


class AuditSummary(BaseModel):
    audit_id: str = Field(default_factory=lambda: f"audit_{uuid4().hex[:10]}")
    project_folder: str
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    total_units: int = 0
    not_verified_units: int = 0
    total_facts: int = 0
    total_entities: int = 0
    total_findings: int = 0
    findings_by_category: dict[str, int] = Field(default_factory=dict)
    findings_by_severity: dict[str, int] = Field(default_factory=dict)
    findings: list[Finding] = Field(default_factory=list)
    coverage: list[CoverageRecord] = Field(default_factory=list)
    entities: list[Entity] = Field(default_factory=list)
    rules_evaluated: list[dict[str, Any]] = Field(default_factory=list)
