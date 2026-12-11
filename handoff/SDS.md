# SmartPC Expert — SDS v1.0

## Architecture

Layered modular monolith: Streamlit presentation -> consultation service -> pure domain functions; service loads validated knowledge through a separate repository. Domain does not depend on UI or file I/O. No cycles, separate server, DI framework, Docker or additional runtime. Use dataclasses, enums and standard Python collections where useful. Streamlit is the main application dependency. Pin a tested compatible release and document isolated workspace-local installation. Unittest for automated tests and Streamlit AppTest for UI; Playwright if useful for actual end-to-end evidence.

Suggested target layout (names may be refined without changing behavior):

```
app.py
requirements.txt
README.md
smartpc/
  __init__.py
  models.py
  knowledge.py
  inference.py
  compatibility.py
  recommendation.py
  explanation.py
  service.py
data/knowledge_base.json
tests/test_knowledge.py
tests/test_inference.py
tests/test_compatibility.py
tests/test_recommendation.py
tests/test_service.py
tests/test_app.py
```

Keep current harness, test_harness.py, AGENTS.md and Beads intact. Do not reinitialize or redesign the harness. If a governance change is demonstrably necessary, request approval separately. Use existing risk-based verification, Bead-specific evidence receipts and approvals; do not manually bypass hooks.

## Module contracts

- models: UserRequirements, KnowledgeBase, DerivedRequirements, InferenceStep, CompatibilityResult, Recommendation, ConsultationResult.
- knowledge: load_knowledge(path), validate_knowledge(data). Validate IDs, types, allowed operators/merge modes/stages, fields, value domains, supported predicate registry and cross-references. Missing required fields must fail validation or make affected candidate not verified, never default to compatible. Unknown rule or predicate must be explicit error. JSON rules are data, not executable code.
- inference: infer(facts, rules) -> derived requirements and trace. Preserve immutable inputs; deterministic stage order, priority descending then ID ascending; only supported eq/ne/gt/gte/lt/lte/contains conditions (AND). Apply finite MAX/OR/UNION merges, scalar value_from -> singleton for union. Track activations with relevant input facts; stop at fixed point. Reject unsupported nonmonotonic rules; TYPE04 is isolated fallback after device selection, not a general negation loop. Missing condition facts never satisfy comparisons, including ne. No eval. Use KB defaults and phase_order, not duplicated hardcoded SPEC/TYPE conclusions. No RETE or external rule engine.
- compatibility: check_compatibility(build) -> compatible / incompatible / not_verified plus per-predicate reasons. Dispatch COMP01..14 by fixed allowlisted predicate names supplied by JSON. For partial search evaluate only constraints whose inputs are available; distinguish deferred from unknown in final build. A discrete GPU not selected is represented explicitly, and GPU-only constraints are not applicable (pass by explicit N/A, not a missing-data shortcut). Required PSU connector counts are combined across board/GPU/storage; PSU demo watts use exact KB formula. CPU cooler included, socket/capacity/height verified. No physical hardware certification claim.
- recommendation: recommend_laptops and recommend_desktops using inferred constraints, catalog and budget. Laptop filter then stable rank. PC backtracking + pruning with order CPU -> board -> RAM -> GPU/iGPU -> SSD -> case -> PSU, or equivalent proven correct order. Reject partial branches only for known violations, over-budget or sound lower bounds. Complete builds must satisfy all inferred requirements, COMP and BUD predicates. BUD03 prunes unnecessary discrete GPU when the selected CPU's iGPU already meets graphics requirements and discrete is not mandatory; do not interpret iGPU as zero cost external part. Use nominal storage 1000 GB for 1 TB, integer prices. Count ranking fit using KB contract. Use stable canonical IDs. Top three per type; no reference-only market products. Verify pruning against an independently implemented exhaustive oracle on supplied catalog; compare ordered top results with identical eligibility/rank rules rather than assuming historical fixture counts are final product outputs.
- explanation: explain(actual trace, candidate, evaluated checks). Include activated rule IDs, matched facts, proposed and resulting conclusions, candidate-specific eligibility, total, reserve and remaining budget. No fake rule activations; distinguish applied, not applicable and not evaluated. No-result explanations based on actual rejection evidence or clearly stated constraints.
- service: consult(input, knowledge) -> consultation result. Validate input and knowledge; infer types/specifications; require reserve when relevant; find candidates; assemble trace and results. Pure domain can be tested without Streamlit.
- app: one Vietnamese page. Form for budget, explicit/auto type, six purposes (multi-select), mobility, workload, upgrade priority, peripherals and reserve when appropriate. Show validation errors, inferred requirements, up to three options per type, simple comparison, expandable rule trace, component checks, cost breakdown and remaining budget. Handle no-result and data errors. Use session state appropriately; changing/re-submitting inputs cannot show stale recommendations as current. Persistent synthetic-data disclaimer. No real store links or claims for demo items. AppTest and actual local smoke run.

## Data contract

The supplied handoff/knowledge_base.json is the unchanged approved P06 artifact. Preserve its schema, 35 rules, 38 synthetic records and 16 reference observations. Copy to data/knowledge_base.json; the latter becomes runtime source of truth. Avoid two independently edited runtime copies. Use only demo_catalog for recommendations. Historical verification is offline fixture evidence, not app acceptance. Report any inconsistencies; do not silently invent or change data to make tests pass. Exact schema rule definitions (TYPE, SPEC, COMP, BUD) and data_policy are authoritative for implementation details. SRS governs user-visible behavior. If a real conflict cannot be resolved without changing scope, record a blocker and request decision. Do not expose internal chat history.

## Implementation order (suggested dependency groups)

Foundation -> models/knowledge -> inference + compatibility -> laptop + PC recommendation -> explanation/service -> UI -> integrated verification. Antigravity chooses concrete Beads and dependency graph. Reuse verified baseline, no new harness construction. Do not require a fixed set of redundant subagents or run full regression after every small edit. Test changed behavior, independent oracle, boundaries, negative cases and actual UI. Finish with applicable full-suite integration and evidence before declaring ready for P09.
