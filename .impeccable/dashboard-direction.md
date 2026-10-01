# Dashboard implementation brief

Mode: Operate. Scope: reconstruct the existing console in React from the owner's
dashboard.pen layout and DESIGN.md system. This is an extension of the owner's
established visual world, not a replacement identity or concept exercise.

## Direction contract

THESIS: show Production health, financial authority and investigation paths in
the compact console composition already designed by the owner.

OWN-WORLD: DESIGN.md supplies Geist typography, graphite dark tokens, semantic
status colors and dense tables. MCP-read dashboard.pen supplies light tokens,
240px sidebar, collapsible groups, 48px context bar and panel geometry.

STORY: scan service state, inspect account-wide metrics and scoped position/order
rows, then open the existing detail pages. Production and Research stay isolated.

FIRST VIEWPORT: eight status cells, five metrics, equity-history panel on the left
and risk panel on the right. Positions/reconciliation and orders/audit follow.
Refresh is above the status strip. Theme switching is in the context bar.

FORM: owner-pinned console composition, no concept seed because the established
world and composition are already specified. Light and dark are explicitly
requested. Mobile stacks panels and provides a workspace selector and navigation.

FINISH: unreviewed and undocumented is unfinished; this build ends with the
finish review, the verdict, DESIGN.md, and every shipping raster carrying its
provenance.

## Truth constraints

Use only existing Production GET contracts. Preserve decimal strings; no P&L,
exposure percentage, equity history, backup time or qualification scores can be
invented. Keep history and unsupported metrics explicitly unavailable. Risk
utilization/drawdown remain raw values labelled as reported, because units are
not specified by the read contract. Pair scope only filters rows, never cash.
Screenshots are verification artifacts, not shipping assets.

## Verification

Baseline: dc2d89c248ef0ceb209b620219bac1a20481a136 plus preserved owner WIP.
Targeted composition RED: two failing behavioral assertions, one boundary PASS.
Frontend suite GREEN: 38 tests. Typecheck and build passed. Browser verified
both themes at 1440px and 390px, workspace switching and 62px sidebar collapse.
First inspection found a long provenance hash overflowing mobile; wrapping fixed.
Detector findings: Geist font warnings only; DESIGN.md explicitly requires Geist.
