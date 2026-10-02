# UI Redesign Plan: Match pen.dev dashboard.pen Design

## Overview
Align the React frontend with the pen.dev design (`dashboard.pen`) which represents the authoritative visual specification.

## Current State Analysis

### pen.dev Design (dashboard.pen) - Target
- **Design Tokens**: Comprehensive system ($bg-canvas, $bg-sidebar, $surface, $surface-2, $surface-3, $border, $border-strong, $text-primary, $text-secondary, $text-tertiary, $blue, $blue-bg, $green, $amber, $indigo, $bar-neutral, $grid)
- **Sidebar**: 240px fixed, brand with logo mark + "INDODAX SYSTEMATIC / Production Console", Environment badge (SHADOW), collapsible nav groups (OVERVIEW, TRADING, RISK, VENUE, RESEARCH, OPERATIONS, SYSTEM), footer with host info + collapse control
- **Top Bar**: 48px, breadcrumb (Production Console > System Scope > Current Page), Scope selector (All pairs, BTC/IDR, ETH/IDR), Status Cluster (UTC clock, SHADOW badge, Recon status, bell, operator avatar)
- **System Status Strip**: 9 horizontal cards (Execution Mode, Venue, Market Data, Reconciliation, OMS, Risk, Release, Last Backup)
- **Primary Metrics**: 5 metric cards (Portfolio Equity, Daily P&L, Exposure, Drawdown, Available Cash) with values, meta/comparison rows, sparklines
- **Chart Row**: Portfolio Equity & Drawdown chart with legend, segmented time control (1H/6H/24H/7D/30D/90D), Y-axis, area+line chart, markers (ORDER, FILL, WARN, RELEASE), crosshair, tooltip

### Current React Implementation - Source
- Simpler token set in `tokens.css`
- Basic sidebar with flat nav groups
- Simple top bar with context + time
- Basic status strip (7 items)
- Simple fact tables, no metric cards or charts
- No sparklines, no chart visualizations

## Implementation Phases

### Phase 1: Design Tokens & Foundation (`tokens.css`)
- [ ] Extend CSS custom properties to match pen.dev token system
- [ ] Add font families (Geist Sans, Geist Mono) - already present
- [ ] Map pen.dev semantic tokens to CSS variables
- [ ] Ensure dark mode defaults match

### Phase 2: App Shell & Layout (`App.tsx`, `context.ts`)
- [ ] Update sidebar to 240px with brand, environment badge, collapsible nav groups
- [ ] Update nav structure to match pen.dev groups (OVERVIEW, TRADING, RISK, VENUE, RESEARCH, OPERATIONS, SYSTEM)
- [ ] Add top bar with breadcrumb, scope selector, status cluster
- [ ] Update mobile navigation for new structure
- [ ] Update route structure in `context.ts` to match new nav groups

### Phase 3: System Overview Page (New Components)
- [ ] Create `SystemStatusStrip` component (9 status cards)
- [ ] Create `MetricCard` component with sparkline support
- [ ] Create `PrimaryMetricsRow` component (5 metric cards)
- [ ] Create `EquityChart` component with legend, time selector, Y-axis, area/line, markers, tooltip
- [ ] Create `ChartRow` component
- [ ] Replace `ProductionOverviewPage` with new design

### Phase 4: Other Production Pages Consistency
- [ ] Update `OperationsPage`, `PortfolioPage`, `PositionsPage`, `OrdersPage`, `ReconciliationPage`, `RiskPage`, `ReleasesPage`, `AuditPage` to use new design language
- [ ] Ensure consistent panel styling, status indicators, evidence panels

### Phase 5: Polish & Responsive
- [ ] Verify responsive breakpoints match pen.dev (900px, 600px, 360px)
- [ ] Test all pages in mobile/tablet/desktop
- [ ] Verify accessibility (ARIA, focus states, contrast)

## File Changes Required

### Modified
- `frontend/src/styles/tokens.css` - Extended design tokens
- `frontend/src/app/context.ts` - Updated route groups
- `frontend/src/app/App.tsx` - New shell layout
- `frontend/src/features/production/pages.tsx` - New page components

### New Components (can be in pages.tsx or separate files)
- `SystemStatusStrip` 
- `MetricCard` / `Sparkline`
- `PrimaryMetricsRow`
- `EquityChart` / `ChartLegend` / `TimeRangeSelector` / `ChartTooltip`
- `ChartRow`

## Design Token Mapping (pen.dev → CSS)

| pen.dev Token | CSS Variable | Value (from pen.dev) |
|---|---|---|
| $bg-canvas | --bg-canvas | #0d0f12 |
| $bg-sidebar | --bg-sidebar | #0a0c0f |
| $surface | --surface | #13161b |
| $surface-2 | --surface-2 | #181c22 |
| $surface-3 | --surface-3 | #20262e |
| $border | --border | #292f38 |
| $border-strong | --border-strong | #353c47 |
| $text-primary | --text-primary | #e7e9ed |
| $text-secondary | --text-secondary | #a9afb9 |
| $text-tertiary | --text-tertiary | #7b838f |
| $blue | --blue | #6ea8fe |
| $blue-bg | --blue-bg | (rgba with blue) |
| $green | --green | #63c18a |
| $amber | --amber | #d7a85d |
| $indigo | --indigo | #918cd8 |
| $bar-neutral | --bar-neutral | #7b838f |
| $grid | --grid | #292f38 |

## Notes
- The pen.dev design uses "SHADOW" environment - this maps to the paper/shadow mode in the prototype
- Lucide icons used in pen.dev; current code uses @phosphor-icons/react - need to map or add lucide-react
- Chart implementation will need a charting library or custom SVG (pen.dev uses path geometries)
- Sparkline paths in pen.dev are hardcoded; will need dynamic generation