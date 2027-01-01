# ExcelFlow AI

Turn formula-bearing Excel workbooks into an interactive calculator with editable input assumptions, recomputed results, dependency diagrams, sensitivity charts, and explainable cell-role suggestions.

Inspired by a fixed transport-cost estimator: instead of writing a new interface for every costing spreadsheet, ExcelFlow reads each workbook's formulas and dependencies and generates a reusable model studio. The included transport, lending and sales examples are invented, not employer documents.

## Run locally

Requires Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:8800. Try a built-in example or upload a formula-bearing .xlsx file, verify the suggested inputs/outputs, then edit assumptions. The studio offers CSV export, downloadable sample spreadsheets, dependency flowcharts, sensitivity scenarios and a selected-output composition chart.

## Architecture

```text
.xlsx upload
   |
   +-- Workbook inspection / limits / openpyxl
   |
   +-- Formula tokenizer -> AST -> dependency graph
   |                            -> deterministic evaluator
   |
   +-- Structural, formatting and label features
   |                            -> trained random forest -> editable role suggestions
   |
   +-- Flask API -> HTML / CSS / JavaScript model studio
                 -> baseline/current output, graphs, sensitivity and CSV
                 -> optional context-grounded AI explanation
```

Calculation is **not** performed by ML or an LLM. The formula interpreter is the source of numerical results; machine learning only suggests whether a cell is a label, input, constant, intermediate calculation or output. Users can override suggestions. Formulas with unsupported features or invalid references produce explicit errors.

### Formula coverage

Supported subsets include arithmetic, comparisons, percentages, ranges, named ranges, absolute and cross-sheet references; SUM, AVERAGE, MIN, MAX, MEDIAN, COUNT, COUNTA, PRODUCT, SUMPRODUCT, SUMIF(S), COUNTIF(S), AVERAGEIF(S), IF, IFS, IFERROR, IFNA, AND, OR, NOT, ABS, ROUND, ROUNDUP, ROUNDDOWN, INT, TRUNC, MOD, SQRT, POWER, LEN, LOWER, UPPER, TRIM, CONCAT, CONCATENATE, LEFT, RIGHT, MID, ISNUMBER, ISTEXT, ISBLANK, exact INDEX/MATCH, VLOOKUP/HLOOKUP, XLOOKUP, PMT and NPV.

This is not a replacement for all of Excel: VBA/macros, external workbook links, table/structured references, dynamic spill/array formulas, volatile functions, approximate lookups, circular references and unsupported date/time or other functions are not guaranteed or implemented. Excel coercion, blank/error and formatting semantics can differ. Review all workbook results against Excel before using for business decisions. .xls, .xlsm, .csv, PDF and PowerPoint are not accepted; PowerPoint does not ordinarily contain executable workbook formulas.

The interpreter runs formulas as restricted syntax, not arbitrary Python code. The upload also compares recalculated baseline values to saved Excel formula caches when available and reports mismatches and missing caches. Saved values may be stale; this is a consistency check, not a proof of equivalence. The upload limit is 5 MB; decompression and calculation complexity are bounded. The pie chart displays user-selected non-negative numbers; select comparable quantities that represent parts of a meaningful whole. Known conflicting units and selected outputs that depend on one another are blocked, and the user must confirm comparability before displaying the chart.

### Machine learning

Training creates synthetic labeled examples with randomized positions, number formats, labels, styles and some multi-sheet structures. The scikit-learn RandomForestClassifier (48 trees, depth 10, balanced class weights) uses 20 features: cell data type, styling, text cues, formula dependency counts, neighbouring text, position and protection.

| Evaluation | Result |
|---|---:|
| Training | 108 workbooks / 2,908 cells |
| Held-out evaluation | 24 workbooks / 652 cells |
| Held-out cell-role accuracy | 97.24% |
| Held-out macro F1 | 94.45% |

Three whole synthetic scenario families are withheld from training. Labels and spreadsheet skeletons are synthetic; they represent a small set of patterns and may resemble each other. These metrics are not evidence of generalization to all real Excel formats or formula arithmetic accuracy. The tree ensemble is portable JSON, so inference needs neither scikit-learn nor a pickle loader. Full report and confusion matrix: model/metrics.json.

Retrain and test:

```bash
pip install -r requirements-train.txt
python -m training.train
python -m unittest discover -v
```

### Independent formula validation

The validation suite independently constructs **20 synthetic workbooks** for transport, invoice, payroll, finance, inventory and other models. Each has a baseline and edited-input scenario (**40 total**). Expected values are independent Python calculations or manually derived constants: **108 passing oracle comparisons** in the initial release. API tests also upload/recalculate all 20 and cover invalid uploads, error handling, session isolation, sample files and the explanation endpoint.

```bash
python -m unittest discover -v
```

### AI assistant and privacy

By default, the assistant gives local formula-grounded explanations with actual baseline/current results. The default is not an LLM. An optional OpenAI-compatible chat-completions endpoint can be configured via server environment variables (see .env.example). A user must opt in before selected output formulas/values and the question are sent. It never receives the full workbook, and it is not used for calculation. The external provider path requires a valid key and has not been live-tested without one.

Uploads are session-scoped and held in bounded process memory (no upload file is written to disk). They expire on access after one hour and the background cleanup removes expired entries every 30 seconds. Files are not added to version control. Restart or eviction can require re-upload. This is not a production-hardened service; public hosts can sleep and users should not upload sensitive workbooks.

### Deploy

A free Render web-service configuration is included. Build command:

```bash
pip install -r requirements.txt
```

Start command:

```bash
gunicorn -w 1 --threads 4 --timeout 60 app:app
```

Use a single worker while relying on the in-memory cache. Health endpoint: /health. Metrics endpoint: /api/metrics.
