# Ruff lint debt baseline

Date: 2026-09-21

The first CI run that reached full-repository Ruff after the test-suite repair reported **1101
findings**, with 387 marked automatically fixable. These findings pre-date and span the research
implementation broadly; converting them all in the same safety-hardening change would create a
large non-semantic diff and unnecessary regression risk.

This is not treated as "lint clean".

Current CI policy is intentionally staged:

1. Run Ruff fatal correctness rules (E9, F63, F7, F82) across all `src` and `tests`.
2. Run the complete configured Ruff ruleset on newly introduced safety-boundary files.
3. Keep full pytest mandatory.
4. Reduce the remaining style/modernization debt in dedicated refactor batches, with tests green
   before and after each batch.
5. Expand strict-lint scope as each subsystem reaches zero-debt.

Production release gates must not weaken fatal static checks. Full repository style cleanup remains
required before claiming repository-wide Ruff cleanliness, but it is not allowed to block critical
runtime correctness fixes by forcing an unrelated 1000+ finding rewrite.

## Update 2026-10-07 (A5)

Measured with `ruff check src tests --output-format=json`: **1199 findings** (1101 on 2026-09-21 and
it grew while new code landed outside the strict paths). Composition: E501 line length 933
(78%, not auto-fixable), F401 unused import 93, I001 import order 61, pyupgrade UP* ~70, and a
tail of 5-14 each (E741, F841, B905, E712, B007, B023).

Concentration: `src/indodax_lab/models` 252 and `tests/unit/lab/models` 152 (1/3 of the debt),
then `paper` 77, `features` 44, `labels` 39, `operations` 27, `reporting` 26, `strategies` 25,
`backtest` 25, `runtime` 24, `evaluation` 20.

Done in this batch: the nearly-clean directories were brought to zero and every zero-debt
subsystem now sits in the strict CI step (contracts, data, market, mcp, observability, pipelines,
portfolio, security, universe and the matching test directories, plus `tests/property`), so they
cannot regress. Not done, deliberately: a mass `ruff --fix` or line-wrapping rewrite of the
remaining ~1200 findings, which would put a large non-semantic diff in front of the independent
reviewer at the moment review capacity is the scarce resource.

Next batches, in order of cost/benefit: (1) `ruff --fix` for I001/UP* on one package at a time
with its tests green before and after; (2) F401 after checking re-exports; (3) E501 in `models`.
