# ExcelFlow AI — spreadsheet model studio

[**Live demo**](https://excelflow-ai.onrender.com/) · [**Source code**](https://github.com/omkumargupta3000/ExcelFlow-AI)

Turn formula-bearing Excel workbooks into an interactive calculator. Upload a workbook and, when needed, its explicitly supplied linked .xlsx files. A deterministic Excel formula execution engine performs calculations, while machine learning assists only with classifying cell roles. Change assumptions, review results, follow formula dependencies, and explore what-if charts. The tool was inspired by the challenge of manually implementing a transport-cost estimator for specific spreadsheets. It generalizes that workflow without copying any employer data or requiring manual formula rewrites.

The public demo uses a free server and may need a minute to wake. Please use invented or non-sensitive sample files.

## Try the workflow

1. Select **Upload Excel file**, drag and drop, or open a sample (transport, loan, margin or linked budget). The calculator opens directly.
2. Use **Check cells** to review and correct suggested roles, editable inputs and displayed results. Low-confidence suggestions say “Please check”, not a fabricated guarantee.
3. Edit an input; the calculator recalculates after a 300 ms debounce. A blank or invalid numeric draft is not silently converted to zero. Last valid results are labelled stale, and scenario tools and exports are blocked until valid inputs return.
4. Follow **Formulas** to understand the calculation, and **Charts** for sensitivity/composition. Each result retains its actual workbook reference.
5. Open **Ask assistant** in the bottom-right. Its local calculation tools use three examples based on actual workbook labels. For example, on the transport sample, ask “What if diesel price increases to 100 and mileage changes to 4?” or “What if cost per kilometer increases to 60?” The former calculates two simultaneous input changes; the latter searches for verified one-input alternatives to reach a formula result. Preview an alternative and apply it only if you choose.
6. Export results to CSV. The original workbook remains unchanged.

The interface uses plain HTML/CSS/JavaScript served by Flask, local SVG icons and no CDN. Its four workflow tabs appear only after upload. Desktop uses a two-column calculator and a separate assistant panel; mobile stacks the panels and reserves a separate assistant control row. Tested at 360 px and 390 px with no document-level horizontal scrolling; large formula graphs have their own intentional scroll area.

Included sample downloads: [transport](examples/transport.xlsx), [loan](examples/loan.xlsx), [profit](examples/profit.xlsx), [linked budget](examples/Budget.xlsx) and [supplier rates](examples/Rates.xlsx). These are original synthetic examples, not real business or employer workbooks.

## Run locally

Requires Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:8800.

## Architecture

```text
.xlsx upload      optional explicitly supplied companion files
    |                            |
    +--- Openpyxl, bounded archive inspection, link-manifest reader
    |
    +--- Formula tokenizer -> abstract syntax tree (AST)
    |                           |-> dependency graph
    |                           |-> deterministic evaluator
    |
    +--- 20 cell features -> trained random forest -> role suggestions
    |
    +--- Flask JSON API -> HTML / CSS / JavaScript studio
                        |-> calculator, formula map, scenario charts
                        |-> bounded assistant intent router
                            |-> inspect / trace / verify / calculate / compare
                            |-> multi-input what-if / goal seek / sensitivity tools
                            |-> optional external LLM narration
```

**Machine learning assists cell-role classification only. Calculation is not performed by ML or an LLM.** The deterministic Excel formula execution engine is the numerical authority. The classifier predicts possible cell roles, and the user confirms them. The assistant invokes specific local tools and reports their actual calculations; it does not have arbitrary code execution, network access to workbook links, or a general-purpose autonomous LLM in the default deployment.

### Supported formulas

The supported subsets include:

- Arithmetic, comparisons, percentages, cell/range and named references, absolute references, cross-worksheet references.
- SUM, AVERAGE, MIN, MAX, MEDIAN, COUNT, COUNTA, PRODUCT, SUMPRODUCT, SUMIF(S), COUNTIF(S), AVERAGEIF(S).
- IF, IFS, IFERROR, IFNA, AND, OR, NOT.
- ABS, ROUND, ROUNDUP, ROUNDDOWN, INT, TRUNC, MOD, SQRT, POWER.
- LEN, LOWER, UPPER, TRIM, CONCAT, CONCATENATE, LEFT, RIGHT, MID, ISNUMBER, ISTEXT, ISBLANK.
- INDEX and exact MATCH, exact VLOOKUP/HLOOKUP, exact first-to-last XLOOKUP, PMT and NPV.

The tests explicitly cover direct logical/numeric-text arguments in SUM/COUNT, reference-vs-literal semantics, date serial values, exact-match restrictions, and SUMPRODUCT matching array dimensions. Numerical regression coverage includes ROUNDUP, ROUNDDOWN, TRUNC and INT with 15-significant-digit normalization at rounding boundaries; numeric comparisons use the same normalization. A direct formula reference to an empty cell resolves to zero while ISBLANK and aggregate references preserve genuine blanks. Powers are evaluated in the finite real-number domain; zero to a negative exponent, zero to zero, invalid negative fractional powers and invalid PMT periods report Excel-style errors. String concatenation is bounded at 32,767 characters.

This is **not a full Excel replacement**. Macros, VBA, structured references, dynamic arrays/spills, volatile functions, circular iteration, approximate/wildcard lookup modes, and unimplemented functions are not guaranteed. Some formatting, dates, coercion, blank and error semantics may differ. Unsupported or unresolved calculations are returned as explicit errors, never as invented outputs. Review workbook results against Excel before relying on them for business decisions. PowerPoint, PDF, .csv, .xls and .xlsm are not executable workbook inputs here.

### Linked workbooks

ExcelFlow accepts one primary .xlsx and up to three linked .xlsx companions, with **5 MB combined size**, 20 total worksheets and 15,000 populated/styled cells. Add missing companion files with **Upload linked files**. Previously supplied companions are retained during an in-session re-upload; duplicate filenames are rejected.

- Cross-sheet formulas resolve through the actual worksheet graph.
- External filename or indexed-reference metadata resolves against explicitly uploaded workbook basenames in memory (case-insensitive, unique names).
- External workbook links are never fetched from the device, disk path, URL or network, and cached external values are never used to fill missing inputs.
- Missing workbook, worksheet or single linked cell produces #EXTERNAL!; dependent outputs inherit that error, including IFERROR-wrapped formulas. Even an unselected branch with an unresolved external dependency is blocked conservatively.
- A linked range containing blank cells yields an exact amber diagnostic, e.g. “3 of 5 linked cells are empty”. That warning is propagated to affected downstream API results, calculator cards, assistant explanations and CSV status, including IFERROR and unselected branches. Ordinary Excel aggregation of the remaining inputs can produce a partial value, but it is explicitly marked incomplete; incomplete results are excluded from charts.
- In a supplied companion, references back to the named primary can resolve; cycles are detected, not iterated.
- The linked-workbook demo computes a budget from primary assumptions and a supplied rate workbook. The manual test changes both files' input values and verifies downstream total and per-unit cost.

### ML: classification, not formula prediction

The training engine creates synthetic, independently labelled cells with randomised styles, placement and formula structures. The dataset spans 12 domain families and seven structural layouts, including vertical, horizontal, line-item tables, separate settings/summary sheets, scattered cards, period matrices and summary-first layouts. Three domain families and two layouts are withheld from training.

The scikit-learn RandomForestClassifier (64 trees, max depth 12, balanced class weights) uses 20 features: data types, styles, protection, label cues, formula dependency/dependent counts, neighbouring text and relative position. The portable JSON tree ensemble runs without scikit-learn or pickle loading on the demo server.

| Evaluation | Workbooks | Cells | Accuracy | Macro F1 |
|---|---:|---:|---:|---:|
| Training | 270 | 7,094 | — | — |
| Held-out families, known layouts | 60 | 1,568 | 94.32% | 92.05% |
| Held-out families, entirely unseen layouts | 36 | 1,068 | 89.89% | 84.23% |
| **Combined holdout** | **96** | **2,636** | **92.53%** | **88.87%** |

Accuracy is correctly classified cells divided by all held-out labelled cells. Macro F1 averages the per-role F1 scores equally. These are **synthetic role-classification metrics**, not formula accuracy, production performance or a guarantee for arbitrary workbooks. A harder layout usually requires human review. Full per-class and per-layout results: [model/metrics.json](model/metrics.json).

```bash
pip install -r requirements-train.txt
python -m training.train
python -m unittest discover -v
```

The exported JSON model and independently trained scikit-learn model produced identical predictions on all 2,636 held-out cells; repeat training with fixed seeds produces the same artifact.

#### Random Forest vs existing rule-based baseline

Compare the released portable Random Forest directly with the same application rule-based fallback that runs if the model artifact is absent. Both methods use exactly the same held-out synthetic workbooks, labels and runtime feature vectors. No comparison-time fitting or tuning is performed.

| Holdout | RF accuracy | Rule accuracy | RF macro F1 | Rule macro F1 |
|---|---:|---:|---:|---:|
| Known layouts, unseen families (60 workbooks) | 94.32% | 83.93% | 92.05% | 74.62% |
| Entirely unseen layouts (36 workbooks) | 89.89% | 82.58% | 84.23% | 70.00% |
| Combined (96 workbooks / 2,636 cells) | **92.53%** | **83.38%** | **88.87%** | **73.19%** |

On this specific synthetic holdout, the Random Forest classified 2,439 cells correctly vs 2,198 for the unchanged fallback, or +9.15 percentage points accuracy and +15.68 percentage points macro F1. These are cell-role classification results only, not claims about Excel formula accuracy or arbitrary real-world workbooks.

Reproduce the measured comparison (no retraining or scikit-learn required):

```bash
python -m training.compare_baseline
```

The generated [model/baseline_comparison.json](model/baseline_comparison.json) records class supports, precision/recall/F1, confusion matrices, and the exact common evaluation methodology.


### Independent formula validation

The main regression suite independently constructs **20 synthetic workbooks** for transport, invoice, payroll, finance, inventory and other models. Every workbook has a baseline and an edited-input scenario (**40 total**, **108 independent oracle output comparisons**). Expected values come from independently coded calculations or manually derived constants, not the ExcelFlow engine. Additional tests exercise workbook links, arithmetic edge cases, assistant tools, upload validation, expiration and session isolation.

A separate **local-only** compatibility check examined three distinct authorized private workbooks: 2,741 saved non-error formula values and 116 preexisting errors agreed with the engine at baseline. An independent `formulas` 1.3.4 engine then evaluated seven edited-input scenarios per workbook (21 total). It agreed on 2,895 affected numeric formula values (2,712 genuinely changed), plus 72 repeated preexisting errors, with zero mismatches in those tested cases (relative tolerance 1e-8, absolute tolerance 1e-7). Source files and contents are not in this repository. Independent libraries can have their own Excel compatibility limitations; agreement is not proof of universal correctness. For example, an additional public transport-sample audit surfaced a tie-rounding discrepancy with the independent library; the audit reports it rather than hiding it.

Run the optional standalone private-workbook cross-check locally (no uploads):

```bash
pip install formulas==1.3.4
python tools/verify_oracle.py /path/to/workbook.xlsx
```

The script reports aggregate counts only and exits nonzero for mismatches or unverified results. It does not support external-linked files; use the linked synthetic regression tests instead.

### Workbook agent

The default local assistant is a bounded intent router, not a generative model. Its explicit actions are **inspect**, **explain**, **trace**, **compare**, **what_if**, **sensitivity** and **verify**.

The local language parser resolves exact cell IDs or unambiguous workbook label phrases, including km/kilometre/kilometer aliases. Natural what-if questions support up to eight explicit clauses with absolute or relative changes; e.g., “set diesel price to 100 and mileage to 4” produces ₹46,785 operating cost and ₹46.79/km on the original synthetic transport sample. Every confirmed change is passed to the formula evaluator together. A missing, conflicting, or ambiguous clause prevents a partial scenario. Sensitivity runs five separate cases at 80%, 90%, 100%, 110% and 120% of one chosen input.

A calculated output cannot be directly assigned. If you ask to reach ₹60/km, the assistant identifies the actual output formula, traces its upstream dependencies, and searches confirmed numeric inputs one at a time while holding every other current assumption fixed. You can constrain the search with “by changing diesel price”, or state multiple fixed changes and a single desired output. It probes a bounded sign-preserving input range (1/100 to 100 times current magnitude; zero inputs from 0 to 1,000), refines promising brackets, and verifies candidate values with the formula evaluator. It searches at most six candidates, 42 probes per input, 256 total formula evaluations, and a six-second search-start budget. Unsupported, errored or incomplete output values block goal seeking. Discontinuities are not accepted unless the evaluator actually reaches the target within the stated tolerance (max of 1e-9 absolute or 1e-9 × target magnitude). Rounded outputs can have multiple valid inputs. These are mathematical alternatives, not a uniquely required solution or real-world recommendation; no returned scenario is applied automatically. Choose one verified option to preview its results and then explicitly select Apply scenario. The browser scenario changes, never the source workbook.

A bounded deterministic parser is not a general conversational language model; unusual wording, multiple simultaneous output targets, optimization across multiple adjustable inputs, and inputs outside the declared search domain are not supported. A failed search does not prove that a target is impossible.

The optional OpenAI-compatible LLM endpoint can be configured using server environment variables in .env.example. It only narrates verified tool output and cannot run arbitrary code or replace the calculation engine. Selected context is sent only if the user opts in. **The public release does not have an LLM key configured.** The local agent and trained model work without it.

### Privacy, safety and limits

Private uploads are session-scoped and held in bounded RAM, not written as upload files to disk or pushed to GitHub. They expire after one hour, with background cleanup every 30 seconds. Total cached cells and graph edges are capped to avoid retaining excessive model data; older models may be evicted early. The interpreter does not evaluate arbitrary Python, external links require companion uploads, macros are rejected, archive decompression, graph evaluation, warning fan-out, real-number powers and concatenated text are bounded, and invalid calculations fail explicitly. Upload/sample creation uses a process-local sliding-window rate limit (30 requests per signed session and 60 per server-observed peer per minute by default; the limiter can return HTTP 429 with Retry-After). Production HTTPS uses Secure, HttpOnly, SameSite=Lax cookies; local HTTP development keeps the Secure flag off. The Content Security Policy continues to restrict scripts to this origin and disallows eval and external CDN assets. The pie chart blocks known mixed units and overlapping dependent values, and requires the user to confirm that chart categories represent non-overlapping parts. The optional external model requires separate opt-in.

The free-hosted service is a research demo, not production-hardened; do not upload sensitive employer or personal data to the public service.

### Deployment

Build command: `pip install -r requirements.txt`

Start command: `gunicorn -w 1 --threads 4 --timeout 60 app:app`

Use a single worker with the in-memory model cache and process-local rate limiter. Set EXCELFLOW_PRODUCTION=true on production HTTPS hosts (Render also supplies RENDER=true). Render configuration: render.yaml. Health: /health. Model report: /api/metrics. Workbook upload: POST /api/upload. Scenario: POST /api/calculate/&lt;session token&gt;. Agent: POST /api/assistant/&lt;session token&gt;.

### Frontend micro-interactions

A local CSS/JavaScript motion layer expands cell search, hands off from a workbook
skeleton to the calculator, glides the active tab highlight, responds to checkbox
changes, and opens anchored assistant and reset panels. Fine mouse pointers get
a subtle magnetic upload button and icon tilt; touch and reduced-motion users do
not. Request buttons display real pending states, and five-scenario sensitivity
counts completed responses rather than estimating progress. Edited values may
be reset using a normal keyboard-accessible confirmation or by holding the reset
trigger for 650ms and releasing inside it. No unrelated favorite feature was added.

### Pull request checks and review

Create a feature branch and open a pull request against `main`. GitHub Actions
runs the **ExcelFlow checks** job for every pull request to `main` and every push
to `main`. It checks Python and JavaScript syntax, installed dependency
compatibility, and the full existing regression suite, including the independent
synthetic formula-oracle comparisons, public sample workbooks and ML comparison.
It uses no private files, deployment credentials, or external LLM keys.

Use the pull request checklist and the project-specific review instructions for
independent review (AI-assisted when available). Review findings, fix and retest
as needed, and let the repository owner decide whether to merge. The workflow
does not auto-approve, merge, or deploy changes. To enforce passing CI, enable
the **ExcelFlow checks** required status check and pull-request requirement in
the repository's main-branch protection settings.
