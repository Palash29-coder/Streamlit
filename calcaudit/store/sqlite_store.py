from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Boolean,
    Column,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from calcaudit.models import (
    AuditSummary,
    CoverageRecord,
    Entity,
    Fact,
    Finding,
    ReviewStatus,
)


class Base(DeclarativeBase):
    pass


class AuditRunRow(Base):
    __tablename__ = "audit_runs"

    audit_id = Column(String, primary_key=True)
    project_folder = Column(String, nullable=False)
    created_at = Column(String, nullable=False)
    summary_json = Column(Text, nullable=False)


class FactRow(Base):
    __tablename__ = "facts"

    id = Column(String, primary_key=True)
    audit_id = Column(String, ForeignKey("audit_runs.audit_id"), index=True, nullable=False)
    entity_id = Column(String, index=True, nullable=True)
    attribute = Column(String, index=True, nullable=False)
    value_json = Column(Text, nullable=False)
    unit = Column(String, nullable=True)
    doc = Column(String, nullable=False)
    page = Column(String, nullable=False)
    cell = Column(String, nullable=True)
    bbox_json = Column(Text, nullable=True)
    confidence = Column(Float, nullable=False)
    raw_text = Column(Text, nullable=False)
    extractor = Column(String, nullable=False)


class EntityRow(Base):
    __tablename__ = "entities"

    id = Column(String, primary_key=True)
    audit_id = Column(String, ForeignKey("audit_runs.audit_id"), index=True, nullable=False)
    type = Column(String, index=True, nullable=False)
    canonical_chainage_m = Column(Float, nullable=True)
    aliases_json = Column(Text, nullable=False)
    resolution_tier = Column(String, nullable=True)
    uncertainty_flag = Column(Boolean, default=False)


class FindingRow(Base):
    __tablename__ = "findings"

    id = Column(String, primary_key=True)
    audit_id = Column(String, ForeignKey("audit_runs.audit_id"), index=True, nullable=False)
    category = Column(String, index=True, nullable=False)
    engine = Column(String, index=True, nullable=False)
    rule_id = Column(String, index=True, nullable=False)
    severity = Column(String, index=True, nullable=False)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    evidence_a_json = Column(Text, nullable=False)
    evidence_b_json = Column(Text, nullable=True)
    suggested_action = Column(Text, nullable=False)
    confidence = Column(Float, nullable=False)
    priority_score = Column(Float, nullable=False)
    verified_rule = Column(Boolean, nullable=False)
    status = Column(String, index=True, nullable=False, default=ReviewStatus.PENDING.value)
    reviewer_note = Column(Text, nullable=True)
    needs_human_check = Column(Boolean, default=False)
    root_cause_key = Column(String, nullable=True)


class CoverageRow(Base):
    __tablename__ = "coverage_records"

    pk = Column(Integer, primary_key=True, autoincrement=True)
    audit_id = Column(String, ForeignKey("audit_runs.audit_id"), index=True, nullable=False)
    doc = Column(String, nullable=False)
    page = Column(String, nullable=False)
    type = Column(String, nullable=False)
    engines_run_json = Column(Text, nullable=False)
    extraction_confidence = Column(Float, nullable=False)
    ocr_status = Column(String, nullable=False)
    flags_json = Column(Text, nullable=False)


class SQLiteStore:
    """SQLAlchemy-backed SQLite store for audit runs, facts, entities, findings, and coverage."""

    def __init__(self, db_path: str | Path = "calcaudit.db") -> None:
        self.db_path = str(db_path)
        self.engine = create_engine(f"sqlite:///{self.db_path}", future=True)
        Base.metadata.create_all(self.engine)
        self._session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)

    def save_audit(
        self,
        summary: AuditSummary,
        facts: list[Fact] | None = None,
    ) -> None:
        facts = facts or []
        with self._session_factory() as session:
            session.add(
                AuditRunRow(
                    audit_id=summary.audit_id,
                    project_folder=summary.project_folder,
                    created_at=summary.created_at,
                    summary_json=summary.model_dump_json(),
                )
            )
            for f in facts:
                session.add(
                    FactRow(
                        id=f.id,
                        audit_id=summary.audit_id,
                        entity_id=f.entity_id,
                        attribute=f.attribute,
                        value_json=json.dumps(f.value, default=str),
                        unit=f.unit,
                        doc=f.doc,
                        page=str(f.page),
                        cell=f.cell,
                        bbox_json=json.dumps(f.bbox) if f.bbox is not None else None,
                        confidence=f.confidence,
                        raw_text=f.raw_text,
                        extractor=f.extractor,
                    )
                )
            for e in summary.entities:
                session.add(
                    EntityRow(
                        id=e.id,
                        audit_id=summary.audit_id,
                        type=e.type,
                        canonical_chainage_m=e.canonical_chainage_m,
                        aliases_json=json.dumps(e.aliases),
                        resolution_tier=e.resolution_tier,
                        uncertainty_flag=e.uncertainty_flag,
                    )
                )
            for fnd in summary.findings:
                session.add(
                    FindingRow(
                        id=fnd.id,
                        audit_id=summary.audit_id,
                        category=fnd.category.value,
                        engine=fnd.engine,
                        rule_id=fnd.rule_id,
                        severity=fnd.severity.value,
                        title=fnd.title,
                        description=fnd.description,
                        evidence_a_json=fnd.evidence_a.model_dump_json(),
                        evidence_b_json=fnd.evidence_b.model_dump_json() if fnd.evidence_b else None,
                        suggested_action=fnd.suggested_action,
                        confidence=fnd.confidence,
                        priority_score=fnd.priority_score,
                        verified_rule=fnd.verified_rule,
                        status=fnd.status.value,
                        reviewer_note=fnd.reviewer_note,
                        needs_human_check=fnd.needs_human_check,
                        root_cause_key=fnd.root_cause_key,
                    )
                )
            for cov in summary.coverage:
                session.add(
                    CoverageRow(
                        audit_id=summary.audit_id,
                        doc=cov.doc,
                        page=str(cov.page),
                        type=cov.type.value,
                        engines_run_json=json.dumps(cov.engines_run),
                        extraction_confidence=cov.extraction_confidence,
                        ocr_status=cov.ocr_status.value,
                        flags_json=json.dumps(cov.flags),
                    )
                )
            session.commit()

    def list_audits(self) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.execute(
                select(AuditRunRow).order_by(AuditRunRow.created_at.desc())
            ).scalars().all()
            return [
                {
                    "audit_id": r.audit_id,
                    "project_folder": r.project_folder,
                    "created_at": r.created_at,
                }
                for r in rows
            ]

    def get_findings(
        self,
        audit_id: str,
        category: str | None = None,
        severity: str | None = None,
        engine: str | None = None,
        status: str | None = None,
    ) -> list[Finding]:
        with self._session_factory() as session:
            stmt = select(FindingRow).where(FindingRow.audit_id == audit_id)
            if category:
                stmt = stmt.where(FindingRow.category == category)
            if severity:
                stmt = stmt.where(FindingRow.severity == severity)
            if engine:
                stmt = stmt.where(FindingRow.engine == engine)
            if status:
                stmt = stmt.where(FindingRow.status == status)
            stmt = stmt.order_by(FindingRow.priority_score.desc())
            rows = session.execute(stmt).scalars().all()
            return [self._row_to_finding(r) for r in rows]

    def update_finding_status(
        self,
        finding_id: str,
        status: ReviewStatus,
        reviewer_note: str | None = None,
    ) -> Finding | None:
        with self._session_factory() as session:
            row = session.get(FindingRow, finding_id)
            if row is None:
                return None
            row.status = status.value
            row.reviewer_note = reviewer_note
            session.commit()
            session.refresh(row)
            return self._row_to_finding(row)

    def get_coverage(self, audit_id: str) -> list[CoverageRecord]:
        with self._session_factory() as session:
            rows = session.execute(
                select(CoverageRow).where(CoverageRow.audit_id == audit_id)
            ).scalars().all()
            return [
                CoverageRecord(
                    doc=r.doc,
                    page=int(r.page) if r.page.isdigit() else r.page,
                    type=r.type,
                    engines_run=json.loads(r.engines_run_json),
                    extraction_confidence=r.extraction_confidence,
                    ocr_status=r.ocr_status,
                    flags=json.loads(r.flags_json),
                )
                for r in rows
            ]

    def export_rejected_regression_cases(self, audit_id: str | None = None) -> list[dict[str, Any]]:
        """Export rejected findings with their reviewer notes as regression test cases."""
        with self._session_factory() as session:
            stmt = select(FindingRow).where(FindingRow.status == ReviewStatus.REJECTED.value)
            if audit_id:
                stmt = stmt.where(FindingRow.audit_id == audit_id)
            rows = session.execute(stmt).scalars().all()
            cases: list[dict[str, Any]] = []
            for r in rows:
                fnd = self._row_to_finding(r)
                cases.append(
                    {
                        "test_case_id": f"reg_{fnd.id}",
                        "audit_id": r.audit_id,
                        "expected_outcome": "must_not_emit",
                        "rule_id": fnd.rule_id,
                        "engine": fnd.engine,
                        "category": fnd.category.value,
                        "title": fnd.title,
                        "evidence_a": fnd.evidence_a.model_dump(),
                        "evidence_b": fnd.evidence_b.model_dump() if fnd.evidence_b else None,
                        "rejection_reason": fnd.reviewer_note or "",
                    }
                )
            return cases

    @staticmethod
    def _row_to_finding(r: FindingRow) -> Finding:
        return Finding.model_validate(
            {
                "id": r.id,
                "category": r.category,
                "engine": r.engine,
                "rule_id": r.rule_id,
                "severity": r.severity,
                "title": r.title,
                "description": r.description,
                "evidence_a": json.loads(r.evidence_a_json),
                "evidence_b": json.loads(r.evidence_b_json) if r.evidence_b_json else None,
                "suggested_action": r.suggested_action,
                "confidence": r.confidence,
                "priority_score": r.priority_score,
                "verified_rule": r.verified_rule,
                "status": r.status,
                "reviewer_note": r.reviewer_note,
                "needs_human_check": r.needs_human_check,
                "root_cause_key": r.root_cause_key,
            }
        )
