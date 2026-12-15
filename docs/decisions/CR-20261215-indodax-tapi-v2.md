# CR-20261215 — Indodax venue adapter on TAPIv2 (sprint PM-11)

Status: APPROVED by the owner 2026-12-15 ("gas opsi 2"). Production Main change: reviewed release required before deploy.

## Why

- Indodax now issues only **TAPIv2 keys**. Official doc (`INDODAX-TradeAPI-2-Private.md`): "TAPIv2 can only be accessed with a dedicated TAPIv2 API key ... the existing key cannot be reused". The legacy `/tapi` is kept "for a limited transition period" (no decommission date).
- The bot speaks only legacy `https://indodax.com/tapi` (HMAC-SHA512, `Key`/`Sign`) for balances, open orders, order lookup, place and cancel. The history calls (`/api/v2/order/histories`, `/api/v2/myTrades`) are signed with SHA512 against `https://tapi.indodax.com`.
- 2026-12-15 evidence (read-only probes on ASUS): the owner's new key returns HTTP 200 on `GET https://api.indodax.com/api/v2/account` signed HMAC-SHA256, and `bad_sign` / `-1002` on legacy `/tapi` and on SHA512. Account flags: `canTrade: true`, `canWithdraw: false`. The legacy keys are deleted, so the live trader is **stopped** until this ships.

## Decision

Add a TAPIv2 adapter, keep the legacy adapter (fallback if the owner obtains a legacy key), and select it with one env var at every composition point.

## Verified wire facts (2026-12-15 probes + official doc)

- Base `https://api.indodax.com`. Auth headers `X-APIKEY: <key>`, `Sign: hex(HMAC-SHA256(secret, signed_string))`, `Accept: application/json`.
- GET and DELETE: every param in the query string; `signed_string` = the exact urlencoded query (no `?`). POST: params in an `application/x-www-form-urlencoded` body; `signed_string` = that exact body. Every signed request carries `timestamp` (ms) and `recvWindow` (ms).
- `symbol`: `btcidr`, `BTCIDR` and `btc_idr` are all accepted (probed on openOrders/myTrades/histories). Use lowercase `btcidr` (the existing `_symbol()` helper).
- Errors are JSON `{"code": <int>, "msg": <str>}` with a non-2xx HTTP status. Probed: unknown order → HTTP 404 `{"code": -2013, "msg": "Order not found or not yet available."}`; bad symbol → HTTP 400 `-1121 "Invalid symbol."`; wrong signature/key → HTTP 401 `-1002`.
- No server-time endpoint (`/api/server_time` is 404). `GET /api/v2/account` returns a bare object: `canTrade`, `canWithdraw`, `canWithdrawFiat`, `accountType`, `balances: [{asset, free, locked}]` (strings), `uid`.
- Order ids: create/get/cancel/openOrders return a numeric `orderId` plus `fullOrderId` (`"btcidr-limit-6423"`). `myTrades` and `order/histories` return the full id as `orderId` (histories call the quantity `oriQty`, not `origQty`).

Endpoints (doc): `GET /api/v2/account`; `POST /api/v2/order` (symbol, side BUY|SELL, type LIMIT|MARKET, price, quantity, newClientOrderId ≤36 `[A-Za-z0-9_-]`, timeInForce GTC|MOC); `DELETE /api/v2/order` (symbol + orderId or origClientOrderId; orderId wins); `GET /api/v2/order` (symbol + orderId or origClientOrderId); `GET /api/v2/openOrders` (symbol); `GET /api/v2/myTrades` (symbol, orderId=full id or clientOrderId, startTime/endTime ≤7 d, limit 10..1000, sort); `GET /api/v2/order/histories` (symbol, startTime/endTime ≤7 d, limit 10..1000, sort). Status enum `NEW, PARTIALLY_FILLED, FILLED, CANCELLED, REJECTED`.

Error codes: -1000 unknown/duplicate request, -1001 internal (retry), -1002 invalid credentials, -1003 rate limit (429), -1016 market suspended, -1021 timestamp outside recvWindow, -1022 invalid signature, -1099 resource missing, -1102 mandatory param, 1109 invalid param, 1112/-2013 order not found or not yet available, -1111 quantity validation, -1121 invalid symbol, -1130 trading-rule violation, -2010 order rejected (balance, duplicate client id, other), -2014 key missing, -2015 forbidden (disabled, locked, no permission, IP, wrong TAPI version key).

## Scope (sprint PM-11)

New module `src/indodax_lab/execution/indodax_v2.py`:

1. **`IndodaxV2ReadClient`**: same public read surface and return types as `IndodaxReadOnlyClient` (`get_account_snapshot`, `get_open_orders`, `get_order`, `get_order_by_client_order_id`, `get_order_history`, `get_trade_fills`; same exceptions `VenueReadError`/`VenueAuthenticationError`/`VenueProtocolError`). Reuse the module's existing dataclasses and helpers (`VenueOrder`, `VenueFill`, `VenueBalance`, `VenueAccountSnapshot`, `_decimal`, `_pair`, `_symbol`, `_validate_time_window`, the retry/timestamp logic) by import. Do not copy them. It has no write method.
   - `get_account_snapshot`: `server_time` = the response's HTTP `Date` header (UTC). A missing or unparseable header raises `VenueProtocolError`. Reconciliation freshness depends on it, so a local clock is never substituted. Balances: `available=free`, `hold=locked`, currency lowercased.
2. **`IndodaxV2TradingVenue`** (`TradingVenue` protocol): `submit_order`, `cancel_order`, `get_order`, `get_order_by_client_order_id`. These keep exactly the legacy `IndodaxTradingVenue` semantics: LIMIT+GTC only (else `ValueError UNSUPPORTED_ORDER_SEMANTICS`), price/qty strings from the OMS Decimals unchanged, `newClientOrderId = order.client_order_id`, post-cancel ground-truth lookup, and fail-closed `UncertainVenueSubmissionError` when the post-cancel state is inconclusive. `get_order*` return `None` on an inconclusive answer. `-2013` is **not** confirmed proof ("not yet available"): it returns `None` and never raises `VenueOrderNotFoundError`, and `CONFIRMED_ORDER_NOT_FOUND_ERRORS` policy is unchanged. Every inconclusive lookup logs the venue `code`/`msg` at WARNING; the 2026-12-13 incident hid "No permission" for two days because this was missing.
3. **Write error mapping (submit and cancel), the safety core:**
   - `UncertainVenueSubmissionError` (→ OMS UNKNOWN, never retried) for: timeout, any `requests.RequestException`, HTTP 5xx, codes -1000 and -1001, non-JSON or unparseable body, and a 2xx without `orderId`.
   - `VenueRejectError` (definitive: the venue did not accept) for any 4xx JSON error with a documented code: -1002, -1003, -1016, -1021, -1022, -1102, 1109, -1111, -1121, -1130, -2010, -2014, -2015, and -2013 on cancel. The message carries `code:msg`.
   - A 4xx without a parseable code is uncertain.
4. **Canonical venue order id = the numeric `orderId` as a string.** Full ids from `myTrades`/`order/histories` (`<symbol>-<type>-<n>`) are normalized to `<n>` after checking that the symbol prefix matches the pair (mismatch → `VenueProtocolError`). This keeps fills joinable to OMS orders by `venue_order_id`. Note the production ledger had zero venue fills at cut-over (both 2026-12-13 orders were rejected).
5. **Selection:** env `INDODAX_API_VERSION` = `v2` (default) | `legacy`, any other value → `ValueError`. One factory in `execution/indodax_v2.py` (e.g. `make_read_client(env)`, `make_trading_venue(env)`) used by `runtimes/production/trader.py`, `runtimes/production/control_plane.py`, `cli/reconcile.py`, `cli/resolve_unknown.py`, `execution/read_only_smoke.py`. The credential env names are unchanged (one v2 key may fill both VIEW and TRADE). Lazy imports keep the runtime import closure unchanged (`test_runtime_import_closure.py`).
6. No withdraw, capital or fiat endpoint anywhere: an architecture/security test asserts the module contains no `/capital/` or `/fiat/` path and no `withdraw` method.

Non-goals: MARKET orders, MOC, STP modes, websocket, removing the legacy adapter, any change to OMS/router/reconciliation logic beyond the factory call sites.

## Tests (no network; fake `requests.Session`; temp dirs only)

RED first per behavior. At minimum:
- the SHA256 signature over the exact query (GET/DELETE) and body (POST), with headers;
- account parsing incl. the `Date` header;
- each read method's parse plus order-id normalization incl. a prefix mismatch;
- the submit/cancel error-mapping table, one case per class;
- `-2013` → `None` plus a WARNING with the code;
- the post-cancel inconclusive case → uncertain;
- the factory: default v2, legacy, invalid;
- no withdraw/capital/fiat surface;
- existing trader/reconcile/resolve_unknown tests stay green.

Gates: focused tests; strict `ruff check` on `src/indodax_lab/execution` and new tests (CI list); `python -m compileall -q src`; full `pytest` (OMS/venue contract = repository gate).

## Acceptance

All the above green, handoff `docs/sprints/handoffs/PM-11-HANDOFF.md` with SHA and commands, independent review PASS. The live smoke (owner-approved, after deploy) is read-only `read_only_smoke` on v2 + the trader leaving RECOVERY only on the owner's Resume; first live order = G6 manual micro-live.

## Addendum — probes on a real historical order (2026-12-15 ~15:10Z, read-only)

- `GET /api/v2/order?symbol=btcidr&orderId=<numeric>` → 200 bare object: `symbol` str, `orderId` **int**, `clientOrderId` str, `side`, `price`, `stopPrice`, `origQty`, `executedQty`, `status` (e.g. `FILLED`), `type` (`LIMIT`), `time` **int ms** (no `submitTime`), `fullOrderId` str. Same shape by `origClientOrderId`. By the full id → 400 `-1130`.
- `GET /api/v2/order/histories` rows: `orderId` = full id str (`btcidr-limit-<n>`), `clientOrderId`, `symbol`, `side`, `type`, `status`, `price`, `oriQty`, `executedQty`, `submitTime` int, `finishTime` int.
- `GET /api/v2/myTrades` rows: `tradeId` str, `orderId` full id str, `clientOrderId`, `symbol`, `price`, `qty`, `quoteQty`, `commission`, `commissionAsset`, `isBuyer`, `isMaker`, `time`. Filtering by the numeric id → 400 `{"code": 1109, "error": "Invalid parameter value. ... invalid orderId format"}`: **error bodies use `msg` or `error`**, and positive codes (1109) exist.
- `openOrders` → bare list (`[]` when empty); histories/myTrades → `{"data": [...]}`.
