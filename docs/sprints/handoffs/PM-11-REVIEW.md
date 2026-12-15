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
