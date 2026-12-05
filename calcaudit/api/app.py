from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from calcaudit.models import ReviewStatus
from calcaudit.pipeline import run_audit
from calcaudit.store.sqlite_store import SQLiteStore

app = FastAPI(title="CalcAudit-DPR API", version="0.1.0")


def _get_store() -> SQLiteStore:
    db_path = os.environ.get("CALCAUDIT_DB", "calcaudit.db")
    return SQLiteStore(db_path)


class AuditRequest(BaseModel):
    folder: str


class ReviewDecisionRequest(BaseModel):
    status: ReviewStatus
    reviewer_note: str | None = None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/audit")
def create_audit(req: AuditRequest) -> dict[str, Any]:
    folder = Path(req.folder)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=400, detail=f"Folder not found: {req.folder}")
    summary, _, fact_store = run_audit(folder)
    store = _get_store()
    store.save_audit(summary, facts=fact_store.facts)
    return summary.model_dump()


@app.get("/audits")
def list_audits() -> list[dict[str, Any]]:
    return _get_store().list_audits()


@app.get("/audits/{audit_id}/findings")
def get_findings(
    audit_id: str,
    category: str | None = None,
    severity: str | None = None,
    engine: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    findings = _get_store().get_findings(
        audit_id,
        category=category,
        severity=severity,
        engine=engine,
        status=status,
    )
    return [f.model_dump() for f in findings]


@app.patch("/findings/{finding_id}")
def update_finding(finding_id: str, req: ReviewDecisionRequest) -> dict[str, Any]:
    updated = _get_store().update_finding_status(
        finding_id, status=req.status, reviewer_note=req.reviewer_note
    )
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Finding not found: {finding_id}")
    return updated.model_dump()


@app.get("/audits/{audit_id}/coverage")
def get_coverage(audit_id: str) -> list[dict[str, Any]]:
    return [c.model_dump() for c in _get_store().get_coverage(audit_id)]


@app.get("/audits/{audit_id}/regression-cases")
def get_regression_cases(audit_id: str) -> list[dict[str, Any]]:
    return _get_store().export_rejected_regression_cases(audit_id)
