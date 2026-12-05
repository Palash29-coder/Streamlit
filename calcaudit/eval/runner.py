from __future__ import annotations

import csv
from pathlib import Path

from calcaudit.eval.baselines import (
    BaselineRunResult,
    run_long_context_calculator_baseline,
    run_plain_llm_baseline,
)
from calcaudit.eval.error_injector import InjectedDefect, inject_errors
from calcaudit.eval.metrics import EvalMetrics, compute_metrics
from calcaudit.extract.llm_adapter import LLMAdapter
from calcaudit.pipeline import run_audit


def format_metrics_markdown(
    metrics: EvalMetrics,
    baselines: list[BaselineRunResult] | None = None,
) -> str:
    lines = [
        "| Category | TP | FP | FN | Precision | Recall | F1 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for c in metrics.per_category:
        lines.append(
            f"| {c.category} | {c.tp} | {c.fp} | {c.fn} | "
            f"{c.precision:.4f} | {c.recall:.4f} | {c.f1:.4f} |"
        )
    lines.append(
        f"| **Micro Average** | - | - | - | "
        f"{metrics.micro_precision:.4f} | {metrics.micro_recall:.4f} | {metrics.micro_f1:.4f} |"
    )
    lines.append(
        f"| **Macro Average** | - | - | - | "
        f"{metrics.macro_precision:.4f} | {metrics.macro_recall:.4f} | {metrics.macro_f1:.4f} |"
    )
    lines.append("")
    lines.append(f"**Page Localisation Accuracy:** {metrics.page_localisation_accuracy:.4f}")
    if baselines:
        lines.append("")
        lines.append("### Baselines")
        for b in baselines:
            status = "SKIPPED" if b.skipped else f"RUN ({b.findings_count} findings)"
            lines.append(f"- **{b.name}**: {status} — {b.reason}")
    return "\n".join(lines)


def write_metrics_csv(metrics: EvalMetrics, csv_path: str | Path) -> Path:
    out = Path(csv_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["category", "tp", "fp", "fn", "precision", "recall", "f1"])
        for c in metrics.per_category:
            writer.writerow([c.category, c.tp, c.fp, c.fn, c.precision, c.recall, c.f1])
        writer.writerow(["micro_average", "", "", "", metrics.micro_precision, metrics.micro_recall, metrics.micro_f1])
        writer.writerow(["macro_average", "", "", "", metrics.macro_precision, metrics.macro_recall, metrics.macro_f1])
        writer.writerow(["page_localisation_accuracy", "", "", "", metrics.page_localisation_accuracy, "", ""])
    return out


def run_evaluation(
    clean_dir: str | Path,
    work_dir: str | Path,
    seed: int = 42,
    llm_adapter: LLMAdapter | None = None,
) -> tuple[EvalMetrics, str, Path, list[InjectedDefect]]:
    """Inject seeded errors into clean DPR copy, run auditor, compute metrics, and emit MD + CSV."""
    work = Path(work_dir)
    perturbed_dir, manifest = inject_errors(clean_dir, work / "perturbed", seed=seed)
    summary, units, _ = run_audit(perturbed_dir)
    metrics = compute_metrics(manifest, summary.findings)
    baselines = [
        run_plain_llm_baseline(units, llm=llm_adapter),
        run_long_context_calculator_baseline(units, llm=llm_adapter),
    ]
    md = format_metrics_markdown(metrics, baselines=baselines)
    md_path = work / "eval_metrics.md"
    md_path.write_text(md, encoding="utf-8")
    csv_path = write_metrics_csv(metrics, work / "eval_metrics.csv")
    return metrics, md, csv_path, manifest
