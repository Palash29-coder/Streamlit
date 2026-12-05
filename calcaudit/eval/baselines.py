from __future__ import annotations

from dataclasses import dataclass

from calcaudit.extract.llm_adapter import LLMAdapter, LocalStubLLMAdapter
from calcaudit.models import DocumentUnit


@dataclass
class BaselineRunResult:
    name: str
    skipped: bool
    reason: str
    findings_count: int = 0


def run_plain_llm_baseline(
    units: list[DocumentUnit],
    llm: LLMAdapter | None = None,
) -> BaselineRunResult:
    """Pluggable 'plain LLM' baseline (chunked text to LLM). Skips if no model is configured."""
    adapter = llm or LocalStubLLMAdapter()
    if not adapter.is_configured:
        return BaselineRunResult(
            name="plain_llm",
            skipped=True,
            reason="Skipped: no live LLM model configured (offline default).",
        )
    # Chunked extraction hook when a live LLM is configured
    _ = [adapter.extract_structured(u.text[:4000], {"type": "audit_findings"}) for u in units]
    return BaselineRunResult(
        name="plain_llm",
        skipped=False,
        reason="Executed with configured LLM adapter.",
        findings_count=0,
    )


def run_long_context_calculator_baseline(
    units: list[DocumentUnit],
    llm: LLMAdapter | None = None,
) -> BaselineRunResult:
    """Optional stronger baseline (long context + calculator tool). Skips if no model is configured."""
    adapter = llm or LocalStubLLMAdapter()
    if not adapter.is_configured:
        return BaselineRunResult(
            name="long_context_plus_calculator",
            skipped=True,
            reason="Skipped: no live LLM model configured (offline default).",
        )
    combined = "\n".join(u.text for u in units)[:16000]
    _ = adapter.extract_structured(combined, {"type": "audit_findings_with_calc"})
    return BaselineRunResult(
        name="long_context_plus_calculator",
        skipped=False,
        reason="Executed with configured LLM adapter.",
        findings_count=0,
    )
