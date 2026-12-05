from __future__ import annotations

import ast
import operator
from pathlib import Path
from typing import Any

import jsonschema
import yaml

from calcaudit.graph.fact_store import FactStore
from calcaudit.models import (
    EvidencePointer,
    Finding,
    FindingCategory,
    Severity,
)


class UnsafeExpressionError(ValueError):
    """Raised when a rule condition contains disallowed AST nodes or injection attempts."""


_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_UNARY_OPS = {
    ast.Not: operator.not_,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}

_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}

_SAFE_FUNCS = {
    "abs": abs,
    "min": min,
    "max": max,
    "len": len,
}


def safe_eval_expr(expr: str, env: dict[str, Any]) -> Any:
    """Evaluate a restricted boolean/arithmetic expression via AST without eval()."""
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise UnsafeExpressionError(f"Invalid expression syntax: {exc}") from exc

    def _eval(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id.startswith("__"):
                raise UnsafeExpressionError(f"Dunder identifier '{node.id}' is forbidden.")
            if node.id in env:
                return env[node.id]
            raise UnsafeExpressionError(f"Unknown variable '{node.id}'.")
        if isinstance(node, (ast.List, ast.Tuple)):
            return [_eval(elt) for elt in node.elts]
        if isinstance(node, ast.UnaryOp):
            op_fn = _UNARY_OPS.get(type(node.op))
            if op_fn is None:
                raise UnsafeExpressionError(f"Unsupported unary op: {type(node.op).__name__}")
            return op_fn(_eval(node.operand))
        if isinstance(node, ast.BinOp):
            op_fn = _BIN_OPS.get(type(node.op))
            if op_fn is None:
                raise UnsafeExpressionError(f"Unsupported binary op: {type(node.op).__name__}")
            return op_fn(_eval(node.left), _eval(node.right))
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                return all(_eval(v) for v in node.values)
            if isinstance(node.op, ast.Or):
                return any(_eval(v) for v in node.values)
            raise UnsafeExpressionError(f"Unsupported bool op: {type(node.op).__name__}")
        if isinstance(node, ast.Compare):
            left = _eval(node.left)
            for op, comp in zip(node.ops, node.comparators):
                op_fn = _CMP_OPS.get(type(op))
                if op_fn is None:
                    raise UnsafeExpressionError(f"Unsupported comparison: {type(op).__name__}")
                right = _eval(comp)
                if not op_fn(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS or node.keywords:
                raise UnsafeExpressionError("Function calls are restricted to safe built-ins without keywords.")
            fn = _SAFE_FUNCS[node.func.id]
            args = [_eval(a) for a in node.args]
            return fn(*args)

        raise UnsafeExpressionError(f"Disallowed AST node: {type(node).__name__}")

    return _eval(tree)


def load_and_validate_rules(
    rules_dir: str | Path | None = None,
    schema_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    base_rules = Path(__file__).resolve().parents[1] / "rules"
    rdir = Path(rules_dir) if rules_dir else base_rules / "compliance_rules"
    spath = Path(schema_path) if schema_path else base_rules / "rule_schema.json"

    import json

    with open(spath, "r", encoding="utf-8") as sf:
        schema = json.load(sf)

    loaded: list[dict[str, Any]] = []
    if not rdir.exists():
        return loaded
    for yfile in sorted(rdir.glob("*.y*ml")):
        with open(yfile, "r", encoding="utf-8") as yf:
            rule = yaml.safe_load(yf)
        jsonschema.validate(instance=rule, schema=schema)
        rule["_file"] = yfile.name
        loaded.append(rule)
    return loaded


def _has_todo_thresholds(thresholds: dict[str, Any] | None) -> bool:
    if not thresholds:
        return False
    for v in thresholds.values():
        if v is None or (isinstance(v, str) and "todo" in v.lower()):
            return True
    return False


def audit_compliance(
    fact_store: FactStore,
    rules_dir: str | Path | None = None,
    schema_path: str | Path | None = None,
) -> tuple[list[Finding], list[dict[str, Any]]]:
    """Evaluate validated YAML compliance rules over extracted Facts.

    Honesty Rule:
    - Unverified rules run in advisory mode and cannot emit Critical.
    - Rules with TODO/null thresholds cannot evaluate numeric bounds and are recorded as skipped_todo.
    """
    rules = load_and_validate_rules(rules_dir=rules_dir, schema_path=schema_path)
    findings: list[Finding] = []
    rule_log: list[dict[str, Any]] = []

    for rule in rules:
        verified = bool(rule.get("verified", False))
        thresholds = rule.get("thresholds", {})
        todo_pending = _has_todo_thresholds(thresholds)
        status_note = "evaluated"

        if todo_pending:
            status_note = "skipped_unverified_todo_threshold"
            rule_log.append(
                {
                    "rule_id": rule["rule_id"],
                    "clause": rule["clause"],
                    "verified": verified,
                    "status": status_note,
                }
            )
            continue

        target_attrs = set(rule.get("applies_to_attributes", []))
        matched_facts = [f for f in fact_store.facts if f.attribute in target_attrs]

        for fact in matched_facts:
            env: dict[str, Any] = {
                "value": fact.value,
                "unit": fact.unit or "",
                "attribute": fact.attribute,
                **thresholds,
            }
            try:
                violated = bool(safe_eval_expr(rule["condition"], env))
            except UnsafeExpressionError:
                continue

            if violated:
                sev = Severity(rule["severity"])
                if not verified and sev == Severity.CRITICAL:
                    sev = Severity.ADVISORY
                desc = rule["description_template"].format(
                    value=fact.value,
                    unit=fact.unit or "",
                    clause=rule["clause"],
                    doc=fact.doc,
                    page=fact.page,
                    **thresholds,
                )
                findings.append(
                    Finding(
                        category=FindingCategory(rule["category"]),
                        engine="compliance",
                        rule_id=rule["rule_id"],
                        severity=sev,
                        title=rule["title"],
                        description=desc,
                        evidence_a=EvidencePointer(
                            doc=fact.doc,
                            page=fact.page,
                            cell=fact.cell,
                            bbox=fact.bbox,
                            stated_value=fact.value,
                            raw_text=fact.raw_text,
                            confidence=fact.confidence,
                        ),
                        evidence_b=EvidencePointer(
                            doc=rule.get("_file", "rule.yaml"),
                            page=1,
                            stated_value=f"{rule['clause']} (verified={verified})",
                            raw_text=rule["condition"],
                            confidence=1.0,
                        ),
                        suggested_action=rule["suggested_action"],
                        confidence=fact.confidence,
                        verified_rule=verified,
                        root_cause_key=f"compliance:{rule['rule_id']}:{fact.entity_id}",
                    )
                )

        rule_log.append(
            {
                "rule_id": rule["rule_id"],
                "clause": rule["clause"],
                "verified": verified,
                "status": status_note,
            }
        )

    return findings, rule_log
