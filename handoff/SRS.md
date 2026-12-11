# SmartPC Expert — SRS v1.0

Approved implementation baseline. Academic project for the Vietnamese market: a rule-based expert system for choosing a new laptop or desktop PC, using a synthetic educational catalog. Local Vietnamese-language Streamlit application on Python 3.12. No accounts, database server, live price collection, AI API, ML, checkout, cloud deployment or complex admin interface. Knowledge maintainer edits JSON files. All demo specifications, performance tiers and prices must be labeled synthetic; market reference observations must never enter recommendation candidates.

## Functional requirements

Must unless marked Should.

| ID | Requirement |
|---|---|
| FR01 | Enter positive integer budget in VND. |
| FR02 | Choose one or more supported purposes. |
| FR03 | Choose laptop, desktop or auto. |
| FR04 | Choose mobility level. |
| FR05 | Choose workload level. |
| FR06 | Specify upgrade priority. (Should) |
| FR07 | Specify whether peripherals are already available. |
| FR08 | Validate input, including peripheral reserve when applicable. |
| FR09 | Infer suitable device type(s). |
| FR10 | Infer CPU requirements. |
| FR11 | Infer GPU and VRAM requirements. |
| FR12 | Infer RAM requirements. |
| FR13 | Infer SSD requirements. |
| FR14 | Merge requirements from multiple purposes. |
| FR15 | Record rule activations. |
| FR16 | Find laptops meeting inferred requirements. |
| FR17 | Reject laptops exceeding budget. |
| FR18 | Rank eligible laptops deterministically. |
| FR19 | Return up to three laptop recommendations. |
| FR20 | Select CPU and GPU or adequate integrated graphics. |
| FR21 | Select a supported compatible motherboard. |
| FR22 | Select RAM and SSD. |
| FR23 | Select PSU and case. |
| FR24 | Check complete desktop compatibility, including included cooler. |
| FR25 | Calculate total build cost including applicable reserved peripherals and cooling. |
| FR26 | Find desktop builds meeting budget and requirements. |
| FR27 | Return up to three eligible desktop builds. |
| FR28 | Display component/product specifications. |
| FR29 | Display total price and remaining budget. |
| FR30 | Explain the recommendation. |
| FR31 | Display actual rule trace. |
| FR32 | Compare options simply. (Should) |
| FR33 | Report no feasible option clearly. |
| FR34 | Allow changes and repeat consultation without stale results. |
| FR35 | Load catalog from JSON. |
| FR36 | Load rules from JSON. |
| FR37 | Validate knowledge base structure and semantic constraints. |
| FR38 | Allow maintenance by editing the JSON file without admin UI. |

## Non-functional requirements

| ID | Requirement |
|---|---|
| NFR01 | Target consultation latency under 2 seconds on the supplied demo catalog; measure computation separately from UI startup and report environment, samples and actual result. |
| NFR02 | Never recommend a configuration violating mandatory modeled compatibility constraints. |
| NFR03 | Same input, rules and catalog produce the same ordered result. |
| NFR04 | Every recommendation has a factual explanation and trace. |
| NFR05 | Vietnamese UI, clear inputs and outputs. |
| NFR06 | Separate UI, orchestration, domain logic and knowledge I/O. |
| NFR07 | New products or rules within the supported schema work without engine edits; new predicates/operators may require code. |
| NFR08 | Handle invalid, missing or infeasible data safely. |
| NFR09 | No personal identity or account required. |
| NFR10 | Local Windows 11 / Python 3.12 deployment. |
| NFR11 | Respect existing harness and no-comment/no-explanatory-docstring source policy; do not weaken governance. |
| NFR12 | Test domain independently of UI. |

## Business rules

| ID | Rule |
|---|---|
| BR01 | Budget is a positive integer VND; reject bools, non-integers and invalid values. |
| BR02 | At least one supported purpose is required. |
| BR03 | Explicit device choice takes precedence over inferred choice. |
| BR04 | Auto chooses laptop for high mobility; desktop for low mobility and upgrade priority; otherwise consider both. |
| BR05 | Merge numeric minimums using MAX, boolean requirements using OR and sets using UNION. |
| BR06 | Never relax mandatory inferred specifications. |
| BR07 | Total price cannot exceed budget. |
| BR08 | Complete PC includes CPU, board, RAM, SSD, PSU, case, included cooler and discrete GPU when required or iGPU inadequate. |
| BR09 | All applicable mandatory compatibility predicates must pass. |
| BR10 | Unknown compatibility is not a pass; incomplete candidates cannot be recommended. |
| BR11 | When desktop is considered and peripherals absent, require explicit nonnegative integer reserve <= budget. Zero is an explicit no-extra-cost assertion; reserve affects desktop only. |
| BR12 | CPU offer includes a verified compatible and adequate cooler in its price; no separate cooler catalog required. |
| BR13 | Rank valid choices by lowest total cost. |
| BR14 | Equal price: descending count of active numeric requirements strictly exceeded (CPU/GPU tiers, RAM, SSD, VRAM only when required); then stable ascending ID or canonical tuple. |
| BR15 | At most three distinct options per recommended device type. |
| BR16 | No feasible result: explain without silently loosening constraints. |
| BR17 | Clearly distinguish synthetic price/specs from dated market references; exclude reference-only items from recommendations. |
| BR18 | Rule explanations and compatibility checks must reflect evaluated facts and predicates, not fabricated traces. |

## Use cases

UC01 enter needs; UC02 infer device type; UC03 recommend laptops; UC04 recommend complete desktop builds; UC05 evaluate compatibility; UC06 inspect explanation; UC07 compare options; UC08 repeat consultation; UC09 maintain JSON knowledge. UC05 is part of desktop recommendation, not a separate mandatory manual PC builder screen. UC09 is file-based maintenance, not a UI. Main flow: validate -> infer -> find and validate candidates -> rank -> display trace/results; alternative flow: invalid input, invalid catalog or no feasible option, with clear message.

The acceptance cases are in ACCEPTANCE_CRITERIA.md. P08 implements the product; final independent product acceptance belongs to P09.
