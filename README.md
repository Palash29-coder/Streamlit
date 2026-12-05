# CalcAudit-DPR

An on-premise, evidence-first neuro-symbolic auditor for highway Detailed Project Reports (DPRs), built for the **NHAI Innovation Hackathon 8.0**.

## Design Principles

1. **LLMs read, code decides:** Models are restricted to optional extraction, entity normalization tie-breaking, and plain-language explanation behind `LLMAdapter`. All findings and arithmetic come from deterministic rules and solvers.
2. **Provenance everywhere:** Every extracted value is a `Fact` with document, page/slide/sheet+cell, bounding box (when available), and confidence. Findings require two verifiable evidence pointers or one pointer plus a deterministic recomputation.
3. **Low-confidence gating:** Extractions with confidence `< 0.85` are flagged `Needs Human Check` and cannot emit `Critical` findings.
4. **Honesty Rule:** Every rule carries a clause reference and `verified` flag (default `false`). Unverified rules run in advisory mode and cannot emit `Critical`. IRC/MoRTH numeric limits are left as `TODO` placeholders (`verified: false`) until verified by a domain engineer.
5. **No fabricated results:** All evaluation metrics are computed at runtime by `calcaudit/eval/` against a seeded ground-truth manifest.
6. **Offline by default:** Zero external API calls at runtime.

## Installation

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

### 1. CLI Audit (JSON, PDF, Excel)

```bash
.venv/bin/python -m calcaudit.cli audit tests/fixtures/sample_dpr --out outputs --db calcaudit.db
```

Outputs:
- `outputs/audit_report.json` and `outputs/findings/<id>.json`
- `outputs/audit_report.xlsx` (`Findings`, `Coverage Log`, `Rule List` sheets)
- `outputs/audit_report.pdf` (includes cropped, highlighted source-page regions where `bbox` exists)

### 2. Streamlit Workbench (Offline)

```bash
.venv/bin/streamlit run calcaudit/ui/app.py
```

### 3. FastAPI Server

```bash
.venv/bin/uvicorn calcaudit.api.app:app --reload
```

### 4. Tests

```bash
.venv/bin/pytest -v
```

To run real-sample regression tests, place DPR files in `data/samples/` and list expected defect strings/rule IDs as bullet points in `docs/expected_findings.md`.

## Architecture

- `calcaudit/ingest/`: PDF (`PyMuPDF` + `pdfplumber` + pluggable `OCRAdapter`), XLSX dual-loader (formulas + cached values), PPTX, DOCX, page/slide/sheet classifier, and `CoverageRecord` tracking.
- `calcaudit/extract/`: `LLMAdapter` / `OCRAdapter` interfaces with offline local stubs and deterministic regex/table extractors.
- `calcaudit/graph/`: Chainage normalizer, piecewise linear `ChainageEquationMapper`, 4-tier `EntityResolver`, and `FactStore`.
- `calcaudit/engines/`:
  - `calculation/boq.py`: `Decimal` line-item, subtotal, grand-total, and GST/contingency/escalation checks.
  - `calculation/workbook_graph.py`: `networkx` cell dependency graph detecting `#REF!`/error cells, hard-coded overrides, and inconsistent column formulas with forward impact tracing.
  - `calculation/msa_vdf.py`: MSA compound growth formula, 4th-power axle-load VDF, mechanistic design detection, and cumulative fatigue damage sum check.
  - `calculation/rates.py`: Median/MAD robust z-score unit-rate outlier detection.
  - `reconciliation.py`, `completeness.py`, `integrity.py`, `compliance.py`, `triage.py`.
- `calcaudit/rules/`: JSON-schema-validated YAML rules evaluated via a restricted AST expression evaluator (no `eval()`).
- `calcaudit/report/`: JSON, Excel, and ReportLab PDF exporters.
- `calcaudit/store/`: SQLAlchemy SQLite persistence for audits, facts, entities, findings, reviewer decisions, and rejected-finding regression exports.
- `calcaudit/eval/`: Seeded error-injection harness, runtime TP/FP/FN + micro/macro F1 + page localisation metrics, and pluggable baselines.

## How to Add a Compliance Rule

1. Create a `.yaml` file under `calcaudit/rules/compliance_rules/` conforming to `calcaudit/rules/rule_schema.json`.
2. Specify `rule_id`, `title`, `clause`, `verified` (`false` until domain-verified), `category`, `severity`, `applies_to_attributes`, `thresholds`, `condition` (restricted AST boolean/math expression using `value` and threshold names), `description_template`, and `suggested_action`.
3. Run `.venv/bin/pytest` to validate schema conformance and rule evaluation.

## Known Limitations

- **CAD & Engineering Drawings:** Full CAD (DWG/DXF) parsing and geometric drawing interpretation are not implemented; drawing lists are audited via extracted tables and title-block text.
- **Scanned-Page OCR:** Without a local OCR binary (e.g., Tesseract), image-only PDF pages cannot be read and are explicitly flagged `not_verified` in the coverage log.
- **Unverified IRC/MoRTH Thresholds:** Compliance rules ship with `TODO` thresholds (`verified: false`) and are skipped until verified numeric limits are supplied.
- **Live LLM Baselines:** `plain_llm` and `long_context_plus_calculator` baselines skip cleanly in offline mode unless a configured `LLMAdapter` is provided.
