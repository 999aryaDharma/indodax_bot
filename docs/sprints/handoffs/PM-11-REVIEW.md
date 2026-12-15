# PM-11 independent review: Indodax TAPIv2 venue adapter

Reviewed SHA: `10b58e0` (diff vs `92b70f9`), spec `docs/decisions/CR-20261215-indodax-tapi-v2.md` at `6d90f75`, including the addendum. Reviewer: independent Opus reviewer (not the implementer). Local only: no network, no keys, no ssh.

## Verdict: CHANGES_REQUIRED

1 Critical, 1 Important, 7 Minor. This is the single full review pass for this SHA.

## Findings

### R1 - Critical - order rows from `GET /api/v2/order` and `openOrders` cannot be parsed (`time`, not `submitTime`)

Where: `src/indodax_lab/execution/indodax_v2.py:196-204`. The override hands the row to `indodax_readonly.py:638`, which reads `submitTime`. Fixture `tests/unit/lab/execution/test_indodax_v2.py:103-110` uses an invented `submitTime` too.

The addendum's probe on a real order shows that `GET /order` returns `time` (int ms), an int `orderId` and `stopPrice`, and no `submitTime`. A probe (fake session, the addendum's exact shape) gives:
- `reader.get_order` / `get_order_by_client_order_id` raise `VenueProtocolError INVALID_TIMESTAMP:submitTime`.
- `venue.get_order` returns `None` on every call, with a WARNING.
- `venue.cancel_order`: the DELETE succeeds, then the ground-truth lookup fails and it raises `CANCEL_ACKNOWLEDGED_BUT_STATE_INCONCLUSIVE`, so every cancel leaves the OMS order UNKNOWN.
- `OrderRouter.resolve_unknown_order` leaves the order UNKNOWN for good. `cli.resolve_unknown mark --as CANCELLED` refuses with `CANCELLED_NEEDS_THE_VENUE_ORDER`, so the operator's escape hatch is gone as well.
- `get_open_orders` with one resting row (assuming openOrders rows have the same shape, which is likely: the CR groups create/get/cancel/openOrders) raises `VenueProtocolError`.

Effect on the live trader (`runtimes/production/live.py`):
- `_reconcile` fails on the first pair that has a resting order. This includes the owner's own manual orders, which `baseline.py:109` parses before filtering. The `get_trade_fills` loop in `read_only_reconciler.py:69-79` is then never reached, so no fills are ingested for any pair. A partial fill on a resting entry stays unbooked and has no stop.
- `_expire_entries` (`live.py:855-866`) gets `None` and `continue`s, so the J6-5 entry TTL cancel never fires. A stale entry rests and can fill hours later. That is a risk-control bypass.
- `_close_finished_orders` never closes anything.
- Any cancel turns into a permanent UNKNOWN on its pair, which holds back that pair's exits, protective stops included (`live.py:659-662`).

Required fix:
- In `_parse_v2_order`, when `submitTime` is absent, take it from `time`. Keep `submitTime` for histories.
- Replace the order fixtures with the addendum's real shapes (int `orderId`, `time`, `stopPrice`, `fullOrderId`) for get-by-id, get-by-client-id, an openOrders row and the cancel ground truth.
- Add regression tests that drive the addendum shape through `OrderRouter.cancel_order` (reaches CANCELLED) and `OrderRouter.resolve_unknown_order` (resolves).

### R2 - Important - venue error text in an `error` key is dropped

Where: `indodax_v2.py:109-115` (`_raise_api_error` reads only `msg`) and `indodax_v2.py:310` (`_write` reads only `msg`).

The addendum shows error bodies like `{"code": 1109, "error": "..."}`. A probe gives:
- Lookup WARNING: `code=1109:message=request_failed`.
- Submit reject: `VenueRejectError("SUBMIT_REJECT:-2010:")`, with an empty reason. The owner cannot tell insufficient balance from a duplicate client id.

The CR requires every inconclusive lookup to log the venue code and message. This is the 2026-12-13 "No permission" failure mode again.

Required fix: use `payload.get("msg") or payload.get("error")` in both places, with tests for `error`-key bodies on a lookup, a submit reject and a cancel reject.

### R3 - Minor - `get_trade_fills(order_id=<numeric>)` always fails

Where: inherited `indodax_readonly.py:546-547`.

The canonical id is numeric, but myTrades accepts only the full id. A numeric id gets 400 `1109` back as a `VenueReadError`. No caller passes `order_id` today.

Fix: in the v2 override, raise `ValueError` early for a non-full id, or build `<symbol>-limit-<n>` (the bot places only limit orders). Add a test.

### R4 - Minor - full-id parser splits the type at the first `-`

Where: `indodax_v2.py:67-68`. A type containing `-` (for example `btcidr-stop-limit-5` on an owner's manual order) raises `VenueProtocolError`. That fails the whole fills read, so reconciliation halts (fail-closed, but noisy).

Fix: take the number with `rpartition("-")`, and prefer `isdecimal()` over `isdigit()`.

### R5 - Minor - read-only processes now import the writer module

Where: `indodax_v2.py:38`. The module imports `indodax_trading` at load time, so `control_plane`, `cli.reconcile` and `read_only_smoke` now load the write-capable module. Verified: the same imports at `92b70f9` loaded no `indodax_trading`. The CR asked for lazy imports. No capability is gained, because the console still refuses trading credentials.

Fix: move `IndodaxV2TradingVenue` to its own module that `make_trading_venue` imports lazily. Add a fresh-interpreter test that the console does not import `indodax_trading`.

### R6 - Minor - writes follow HTTP redirects

Where: `indodax_v2.py:283`. On a 301 or 302, `requests` turns the POST into a GET and drops the body. The likely `-1102` that comes back would be booked as a definitive REJECTED. `X-APIKEY` and `Sign` are also forwarded to the redirect host.

Fix: pass `allow_redirects=False` on writes and treat 3xx as uncertain.

### R7 - Minor - duplicated request code and a narrower lookup catch

Signing and request building exist three times: `_get` (`:117-133`), the inherited `_v2_get`, and `_write` (`:262-281`). One signed-request helper would do.

`_lookup` (`:408-414`) catches only `VenueReadError`. An invalid pair raises `ValueError` out of `get_order`, where the legacy venue never raised. No production caller is affected, because pairs are canonical.

### R8 - Minor - two scripts still build the legacy read client

`scripts/g5_view_only_smoke.py` (the G5 smoke) and `scripts/dev_server.py` (which `dev_stack --production live` uses) still build the legacy read client. Both fail with v2-only keys. This was disclosed in handoff item 6. Follow-up: switch them to `make_read_client`.

### R9 - Minor - no RED run observed

The handoff says RED was never observed as a separate run, and the module did not exist yet, so the first failure was an ImportError. AGENTS.md says that does not count as behavior RED. The behavior was judged on its own merits here. R1 shows the cost: the fixtures encoded an assumed shape, not the venue's real one.

## Verified correct

- Write mapping matches the CR table. Timeout, transport errors, 5xx, non-JSON, a non-object body, `-1000`/`-1001`, an unknown code or no code, a 2xx without `orderId`, and a bad full id all raise `UncertainVenueSubmissionError`. The 13 documented 4xx codes (plus `-2013` on cancel) raise `VenueRejectError`. There is exactly one HTTP call per write and no retry. A 2xx error body is uncertain, never a reject. A string code such as `"-2010"` is parsed; a bool code is refused.
- `-2010` duplicate client id as a definitive reject is safe: a SUBMITTING order is never resubmitted. A restart moves it to UNKNOWN (`live.py:342-351`), and `_release_undispatched` only rejects NEW orders.
- A cancel reject reaches the OMS as UNKNOWN anyway, through the broad `except` in `order_router.py:263`.
- `-2013` on a lookup returns `None` with a WARNING that carries the code. `VenueOrderNotFoundError` is never raised and `CONFIRMED_ORDER_NOT_FOUND_ERRORS` is unchanged.
- The subclassing keeps the `isinstance(IndodaxTradingClient)` permit and SHADOW gates (`order_router.py:61/87/223`, `pipeline.py:121/136`).
- All four `TradingVenue` methods and `_find_order` are overridden. The legacy `/tapi` path (`_sign_payload`, the legacy get/cancel) cannot be reached, and neither can the read client's `_legacy_view_call`.
- Signing: HMAC-SHA256 over the exact query for GET/DELETE and the exact form body for POST, with `X-APIKEY`, `Sign` and `Accept` headers. `timestamp` is monotonic, comes with `recvWindow`, and is re-signed on read retries. Secrets do not appear in `repr` or in logs.
- Account: `server_time` comes from the HTTP `Date` header. A missing, garbage or naive header raises `VenueProtocolError`. It is converted to UTC, which fits `reconciliation.py:104-128`; the 1 s truncation only makes the snapshot look older. Balances: `free` and `locked` map to `available` and `hold`, lowercased, with duplicates refused.
- Ids: a numeric canonical id (int or str) works; a prefix mismatch is a protocol error. Fills normalize to the numeric id, so fills join to OMS `venue_order_id` and to the baseline `_is_bot_order`. Histories parse with `oriQty`, `submitTime` and `finishTime=0`.
- Factory: default v2, `legacy`, an invalid value raises `ValueError`, and an empty value means v2. All five call sites are switched. `control_plane` still refuses trading credentials before building the client.
- No withdraw, capital or fiat surface exists, and a test asserts it.
- Commands: focused tests (`test_indodax_v2.py`, `test_production_live_trader.py`, `test_research_write_firewall.py`, `tests/unit/lab/cli`) gave 225 passed. Runtime import closure, production API requirements, runtime adapters, order router and shadow isolation gave 31 passed. `ruff check src/indodax_lab/execution tests/unit/lab/execution/test_indodax_v2.py` is clean.

## Delta re-review of e685172

Scope: `git diff 10b58e0 e685172 -- src tests docs/sprints/handoffs/PM-11-HANDOFF.md`. This checks the accepted batch (R1, R2 blocking; R3-R7 Minor pulled in) and the contracts the fix touched. It is not a new full audit.

### Verdict: PASS

No new blocking finding.

### RED evidence (checked independently)

I extracted the `10b58e0` source into a scratch dir and added a one-line shim `indodax_v2_trading.py` that re-exports `IndodaxV2TradingVenue` from the old `indodax_v2`. The shim stops an ImportError from passing as RED. Running the new `test_indodax_v2.py` against that source gives 27 failed, 96 passed. Every new R1-R7 test is among the failures, plus the existing tests whose fixture moved to the real shape. This matches the implementer's report.

### Per finding

| ID | Status | Evidence |
|---|---|---|
| R1 | fixed | `_parse_v2_order` (`indodax_v2.py`, v2 override only) falls back from `submitTime` to `time`. Fixtures use the addendum's shape (int `orderId`, `time`, `stopPrice`, `fullOrderId`); histories have their own `_history_row`. New tests cover `OrderRouter.cancel_order` reaching CANCELLED, `resolve_unknown_order` by venue id (CANCELLED to CANCELLED, NEW to ACKNOWLEDGED) and by client id, `cli.resolve_unknown mark --as CANCELLED` succeeding, an openOrders row with `time`, and a row with neither timestamp being a protocol error. My original probe now parses GET /order and openOrders, and `cancel_order` returns the CANCELLED ground truth. |
| R2 | fixed | `_error_text` takes `msg`, else `error`. It is used by `_raise_api_error` and by `_write` (both reject and uncertain messages). Tests cover a lookup WARNING, submit and cancel rejects, an uncertain 4xx carrying the venue text, and `msg` winning over `error`. Probe: `SUBMIT_REJECT:-2010:Insufficient balance`. |
| R3 | fixed | The v2 `get_trade_fills` raises `ORDER_ID_FILTER_NEEDS_THE_FULL_ORDER_ID` for a numeric id before any HTTP call, and passes a full id through. Tested. |
| R4 | fixed | `rpartition` and `isdecimal`. `btcidr-stop-limit-5` gives `5`; foreign, short and non-numeric ids are refused. Tested. |
| R5 | fixed | The writer moved to `execution/indodax_v2_trading.py`, and `make_trading_venue` imports it (and the legacy writer) lazily. A fresh-interpreter test shows that `control_plane`, `cli.reconcile`, `read_only_smoke`, `cli.resolve_unknown` and both read factories load no `*_trading` module. The firewall test now forbids `indodax_v2_trading` for Research and in the fresh-interpreter check. |
| R6 | fixed | Writes pass `allow_redirects=False` and treat a 3xx as `UncertainVenueSubmissionError` (`*_REDIRECT_<status>`), even when the body has an `orderId`. The reader sets `max_redirects=0`, so a real Session raises `TooManyRedirects` instead of following, and `_json_payload` turns a 3xx into a `VenueReadError`. A real-Session test with a 302 adapter shows exactly 2 requests and none to the redirect host. |
| R7 | fixed | One `_signed_request` helper serves the read `_get` and `_write`; the inherited `_v2_get` still has its own copy (acceptable). `_lookup` also catches `ValueError` and returns None with a WARNING. Tested with an invalid pair. |

### Adjacent contracts

- **isinstance gates:** `IndodaxV2TradingVenue` still subclasses `IndodaxTradingVenue`, so the permit and SHADOW gates still apply (`test_the_v2_venue_is_still_a_real_writer_for_the_permit_and_shadow_gates` passes). All four protocol methods and `_find_order` are overridden in the new module. The legacy `/tapi` path (`_sign_payload`, the legacy get/cancel) cannot be reached.
- **Legacy client:** `indodax_readonly.py` and `indodax_trading.py` are untouched by the fix (empty diff). The `time` fallback lives only in the `IndodaxV2ReadClient` override, so the legacy client's v2 history path is unchanged. Legacy tests (`test_indodax_readonly`, `test_readonly_retry_resigning`, `test_read_only_reconciler`, `test_read_only_smoke`, `test_fill_ingestion`) gave 23 passed.
- **`max_redirects = 0`:** it is set on the session the v2 reader receives. In the venue that is the venue's own session, which writes already use with `allow_redirects=False`. The legacy clients build their own sessions and are not affected. Production composition injects no shared session. Non-blocking note: a caller that injected a session shared with other code would have it changed too.
- **`_lookup` catching `ValueError`:** this wraps only the read lookups `get_order` / `get_order_by_client_order_id`. On the cancel path, a None from it leads to `CANCEL_ACKNOWLEDGED_BUT_STATE_INCONCLUSIVE`, which is uncertain and fail-closed. Submit and the DELETE call `_write` directly; there a `ValueError` (unsupported semantics, missing id) still propagates, and the router books it as UNKNOWN or the pre-check refuses it. No write outcome is masked.
- **Create or cancel success body without `orderId`:** it raises `*_MISSING_ORDER_ID`, which is uncertain, so the OMS goes UNKNOWN. With R1 fixed, `resolve_unknown_order` can now resolve the order by client id (tested). This is fail-closed.

### Commands

- `pytest` over `test_indodax_v2.py`, `test_production_live_trader.py`, `test_research_write_firewall.py`, `tests/unit/lab/cli`, `test_order_router.py`, `test_audit_2026_12_money_path.py`, `test_venue_semantics_contract.py`, `test_mode_durability_and_shadow_isolation.py`, `test_runtime_adapters.py`, `test_runtime_import_closure.py` and `test_production_api_requirements.py`: 299 passed.
- Legacy read-path tests: 23 passed.
- `ruff check src/indodax_lab/execution` plus the touched tests: clean.
- Full suite not rerun (delta review).

R8 and R9 stay in the backlog. Still open outside this sprint: the live response shape of `openOrders` rows and of create/cancel bodies is unprobed. The parser accepts both `time` and `submitTime`, and a missing `orderId` is fail-closed. The owner's read-only smoke after deploy is the check.
