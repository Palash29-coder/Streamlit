from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from calcaudit.engines.compliance import (
    UnsafeExpressionError,
    audit_compliance,
    load_and_validate_rules,
    safe_eval_expr,
)
from calcaudit.graph.fact_store import FactStore
from calcaudit.models import Fact, Severity


def test_default_unverified_rules_load_and_skip_todo() -> None:
    rules = load_and_validate_rules()
    assert len(rules) == 6
    assert all(r["verified"] is False for r in rules)

    store = FactStore()
    store.add_fact(
        Fact(attribute="annual_rainfall_mm", value=2500, unit="mm", doc="a.pdf", page=1, raw_text="2500 mm")
    )
    findings, rule_log = audit_compliance(store)
    assert len(findings) == 0
    assert all(r["status"] == "skipped_unverified_todo_threshold" for r in rule_log)


def test_safe_expr_evaluator_blocks_code_injection() -> None:
    assert safe_eval_expr("value > 10 and value <= 20", {"value": 15}) is True
    assert safe_eval_expr("abs(value - 10) > 2", {"value": 5}) is True

    injection_payloads = [
        "__import__('os').system('echo pwned')",
        "open('/etc/passwd').read()",
        "(1).__class__.__base__",
        "eval('1+1')",
        "__builtins__",
        "min(1, 2, key=lambda x: x)",
    ]
    for payload in injection_payloads:
        with pytest.raises(UnsafeExpressionError):
            safe_eval_expr(payload, {"value": 10})


def test_custom_verified_and_unverified_rule_evaluation(tmp_path: Path) -> None:
    rules_dir = tmp_path / "rules"
    rules_dir.mkdir()
    # Unverified rule with Critical requested -> must downgrade to Advisory
    rule_unv = {
        "rule_id": "TEST-UNV",
        "title": "Test Unverified Rule",
        "clause": "Test Clause 1",
        "verified": False,
        "category": "technical_violations",
        "severity": "Critical",
        "applies_to_attributes": ["subgrade_cbr"],
        "thresholds": {"min_cbr": 5.0},
        "condition": "value < min_cbr",
        "description_template": "CBR {value}% < {min_cbr}% ({clause})",
        "suggested_action": "Increase CBR",
    }
    (rules_dir / "r1.yaml").write_text(yaml.safe_dump(rule_unv), encoding="utf-8")

    # Verified rule with Critical requested -> stays Critical
    rule_ver = {
        "rule_id": "TEST-VER",
        "title": "Test Verified Rule",
        "clause": "Test Clause 2",
        "verified": True,
        "category": "technical_violations",
        "severity": "Critical",
        "applies_to_attributes": ["design_speed"],
        "thresholds": {"min_speed": 80.0},
        "condition": "value < min_speed",
        "description_template": "Speed {value} < {min_speed} ({clause})",
        "suggested_action": "Check geometry",
    }
    (rules_dir / "r2.yaml").write_text(yaml.safe_dump(rule_ver), encoding="utf-8")

    store = FactStore()
    store.add_fact(Fact(attribute="subgrade_cbr", value=3.0, unit="%", doc="pave.pdf", page=2, raw_text="CBR 3%"))
    store.add_fact(Fact(attribute="design_speed", value=60.0, unit="kmph", doc="main.pdf", page=4, raw_text="60 kmph"))

    findings, _ = audit_compliance(store, rules_dir=rules_dir)
    assert len(findings) == 2
    by_id = {f.rule_id: f for f in findings}
    assert by_id["TEST-UNV"].severity == Severity.ADVISORY
    assert by_id["TEST-VER"].severity == Severity.CRITICAL
