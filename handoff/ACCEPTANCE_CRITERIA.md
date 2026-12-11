# SmartPC Expert — Acceptance criteria v1.0

P08 must implement and exercise these cases, report evidence and failures honestly; P09 is independent evaluation. Do not change expected results just to pass. Explicit test mapping may group several criteria into one test. Use supplied synthetic catalog for fixtures, not real purchasing advice.

| ID | Scenario | Expected outcome |
|---|---|---|
| AC01 | Zero/negative/invalid budget | Reject input. |
| AC02 | Empty purposes | Require at least one supported purpose. |
| AC03 | Auto + high mobility | Laptop only. |
| AC04 | Auto + low mobility + upgrade priority | Desktop only. |
| AC05 | Explicit laptop | Never override with desktop. |
| AC06 | Programming + video_3d | Merge requirements, including RAM >=32 GB, CPU/GPU tier 3, SSD >=1000 GB, VRAM >=8 GB, discrete required per supplied rules. |
| AC07 | CPU and board socket mismatch | Incompatible; exclude. |
| AC08 | DDR4 RAM and DDR5 board | Incompatible; exclude. |
| AC09 | CPU not supported or BIOS unverified | Incompatible or not verified; exclude. |
| AC10 | Inadequate PSU power or connectors | Exclude. |
| AC11 | GPU exceeds case clearance or slots | Exclude. |
| AC12 | Cooler missing, inadequate or does not fit | Exclude. |
| AC13 | Mandatory compatibility datum missing | Never confirm compatible or recommend. |
| AC14 | Total cost greater than budget | Exclude. |
| AC15 | Total cost exactly equals budget | Eligible if all other constraints pass. |
| AC16 | Desktop considered with no peripherals | Require explicit reserve, apply only to PC total and remaining budget. |
| AC17 | No suitable candidate | Clear no-result state; no relaxation or stale output. |
| AC18 | Multiple eligible candidates | Distinct stable top 3 per device using price, fit and ID; auto-both when applicable. |
| AC19 | Recommendation displayed | Specs, price, synthetic data source label, rule-derived reason and actual trace. |
| AC20 | Repeat same inputs/data | Same ordered results and trace. |
| AC21 | Malformed/semantically invalid JSON | Explicit validation error; no unsafe recommendations. |
| AC22 | Add valid rule using supported schema and stage | Engine uses it without code change. |
| AC23 | Repeated matching rules | Finite termination with correct merged facts. |
| AC24 | Demo catalog consultation | Measure warm computation latency against <2 s target; record environment and samples, not fabricated results. |

## Additional verification

Cover all COMP predicates (including RAM count/capacity, PCIe, board/case, SSD, graphics output, PSU dimensions), all six purposes, multi-purpose merge, both explicit types, auto fallback, heavy workload, duplicate/unknown IDs, rule validation, malformed data, PSU formula/connector boundaries, iGPU versus discrete selection, tie-break, no-result, and budget reserve boundaries. Compare desktop pruning with exhaustive independent enumeration (11,520 raw combinations on unchanged fixture); 1,488 historical compatible combinations are offline-model evidence, not an acceptance shortcut. Verify no real market observation enters results. Run domain unit/integration tests and UI AppTest; local launch and a representative user flow are required. Avoid rerunning unchanged full suites for every edit; reuse valid evidence per harness. Do not delete or weaken baseline harness tests. Record failed/skipped checks and open blockers.

## Definition of Done for implementation

Runnable local app, requirements and concise run guide; JSON baseline intact or explicitly approved changes; implemented FR Must requirements and either implement Should items or report justified deferral; AC mapping with actual commands/results; no known critical defects in required behavior; Beads state accurate with valid receipts; protected changes require human approval; local commit/checkpoint only if permitted; report remaining limitations and P09 readiness. No claim of independent acceptance by the developer agent itself.
