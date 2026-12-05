# CalcAudit-DPR Design Assumptions

1. **Chainage Parsing (`calcaudit/graph/chainage.py`)**:
   - Formats `"140+940"`, `"km 140/940"`, and `"140.940"` are normalized to metres (`140940.0`).
   - Numeric-only inputs `< 1000` are treated as kilometres; `>= 1000` are treated as metres unless an explicit unit is given.
   - If no Existing-to-Design chainage equation table is found, the system never interpolates or guesses; it emits an `Alignment Uncertainty` advisory (`CHN-001`).

2. **Entity Resolution (`calcaudit/graph/entity_resolution.py`)**:
   - Default Tier 1 chainage tolerance is `25.0 m` within matching canonicalized structure types.
   - Default Tier 3 `rapidfuzz` token-sort ratio threshold is `85.0`.
   - Unresolved entities (no chainage and no type+number match) receive `uncertainty_flag = True`.

3. **Honesty Rule & Unverified Thresholds (`calcaudit/rules/`)**:
   - No IRC or MoRTH numeric thresholds are invented or hardcoded.
   - All 6 initial compliance rules in `calcaudit/rules/compliance_rules/` and `calcaudit/rules/axle_loads.yaml` ship with `verified: false` and `TODO` placeholders.
   - Rules with `TODO`/`null` thresholds are skipped during evaluation and logged in the `Rule List` sheet as `skipped_unverified_todo_threshold`.
   - Any unverified rule (`verified: false`) is restricted to `Advisory` severity and can never emit `Critical`.

4. **Low-Confidence Extraction Gating (`calcaudit/models.py`)**:
   - Any finding whose confidence or evidence confidence is `< 0.85` is automatically flagged `needs_human_check = True` and downgraded from `Critical` to `Advisory`.

5. **Offline-by-Default Execution**:
   - `LocalStubLLMAdapter` and `LocalStubOCRAdapter` make zero external network calls.
   - PDF pages lacking a text layer where local OCR is unavailable or produces empty text are flagged `not_verified` in `CoverageRecord`.
