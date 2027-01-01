# ExcelFlow review instructions

Flask, plain HTML/CSS/JavaScript and the deterministic formula engine are
intentional. ML only classifies spreadsheet cell roles; it does not calculate.

When reviewing a pull request, prioritize reproducible correctness regressions
and security defects over cosmetic preferences. Check that:

- Excel numeric semantics, formula errors, linked-workbook missing-cell warnings,
  and conservative propagation remain correct; never guess missing values.
- Upload bounds, rate limiting, session isolation, cookie flags and the existing
  CSP remain intact. Never introduce eval, external scripts, or secret exposure.
- Frontend controls are labelled, keyboard accessible, and support narrow
  screens and reduced motion. Ignore stale requests and preserve API routes.
- Changed calculations have independent expected values in regression tests,
  not outputs generated using the engine under test.
- Training and evaluation data remain synthetic in the public repository.
  ML metrics must not be presented as formula accuracy.
- No tests are deleted or weakened to make a failing change pass.

Report actionable findings with exact file/line, impact and a reproducible case.
State any verification limitation. Do not approve or merge on the owner's behalf.
