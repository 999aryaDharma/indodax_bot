# PM-11 Handoff - Indodax TAPIv2 venue adapter

Spec: `docs/decisions/CR-20261215-indodax-tapi-v2.md`. Owner: implementation agent (Sonnet). Review: independent Opus reviewer. Not merged, not pushed, not deployed.

## What was built

| Path | Change |
|---|---|
| `src/indodax_lab/execution/indodax_v2.py` | new: `IndodaxV2ReadClient`, `make_read_client`, `make_trading_venue` (fix cycle 1 moved the venue out, see below) |
| `src/indodax_lab/execution/indodax_v2_trading.py` | new in fix cycle 1: `IndodaxV2TradingVenue`, imported lazily by the factory |
| `src/indodax_lab/runtimes/production/trader.py` | `compose()` builds venue/reader through the factory (`env=env`) |
| `src/indodax_lab/runtimes/production/control_plane.py` | default `client_factory` is now `None` -> `make_read_client(env=env, ...)`; injected factories unchanged |
| `src/indodax_lab/cli/reconcile.py`, `cli/resolve_unknown.py`, `execution/read_only_smoke.py` | client built through `make_read_client` |
| `tests/unit/lab/execution/test_indodax_v2.py` | new, 100 tests |
| `tests/integration/lab/test_production_live_trader.py` | +1 test: trader composes v2 by default, legacy on `INDODAX_API_VERSION=legacy` |
| `tests/architecture/test_research_write_firewall.py` | `indodax_v2` added to the live-writer module set and to the fresh-interpreter check |

The legacy modules `indodax_readonly.py` and `indodax_trading.py` are untouched.

Design notes:
- `IndodaxV2ReadClient` subclasses `IndodaxReadOnlyClient`. It overrides `_sign` (SHA256), `_json_payload` (accepts a bare JSON list as `{"data": [...]}`, remembers the HTTP `Date` header), `_raise_api_error` (`{"code","msg"}`), the five single-call read methods, and the two static row parsers (id normalization, `origQty`/`oriQty`, `finishTime` 0). `get_order_history` and `get_trade_fills` are inherited and reuse the existing `_v2_get`; the retry/timestamp/resign logic is the inherited one.
- `IndodaxV2TradingVenue` subclasses the legacy `IndodaxTradingVenue` ON PURPOSE. `OrderRouter` and `TradingPipeline` decide the write-permit requirement and the SHADOW-mode ban with `isinstance(venue, IndodaxTradingClient)`. A venue outside that hierarchy would have silently bypassed both gates (found while wiring; covered by `test_the_v2_venue_is_still_a_real_writer_for_the_permit_and_shadow_gates`). All four protocol methods are overridden; no legacy `/tapi` call is reachable. Lookups delegate to an internal `IndodaxV2ReadClient`.
- Writes go through one `_write()` (no retry, one HTTP call). POST signs the exact form body, DELETE the exact query.

## CR requirement -> evidence (all in `tests/unit/lab/execution/test_indodax_v2.py` unless noted)

| CR item | Tests |
|---|---|
| SHA256 over exact query/body + headers | `test_get_signs_the_exact_query_with_sha256_and_v2_headers`, `test_history_endpoints_are_signed_with_sha256_against_the_v2_base`, `test_post_signs_the_exact_form_body_and_sends_it_unchanged`, `test_delete_signs_the_exact_query_and_orderid_wins_over_client_id`, `test_cancel_by_client_id_uses_orig_client_order_id`, `test_read_retries_resign_with_a_fresh_timestamp` |
| Account + `Date` header, never the local clock | `test_account_snapshot_uses_the_http_date_header_not_the_local_clock`, `test_account_snapshot_without_a_usable_date_header_is_a_protocol_error` (missing / garbage / naive) |
| Read methods + id normalization + prefix mismatch | `test_open_orders_parse_bare_list_and_data_wrapper_with_numeric_ids`, `test_get_order_by_id_and_by_client_id`, `test_history_and_fills_normalise_full_order_ids_to_the_numeric_id`, `test_a_full_order_id_for_another_symbol_is_a_protocol_error`, `test_v2_errors_map_to_read_exceptions` |
| Submit semantics (LIMIT+GTC only, strings unchanged, client id) | `test_submit_returns_the_canonical_numeric_order_id`, `test_a_sell_order_is_sent_as_sell`, `test_unsupported_order_semantics_make_no_http_call` |
| Error table, submit | `test_submit_uncertain_outcomes_raise_uncertain_and_never_retry` (13 cases), `test_submit_documented_4xx_codes_are_definitive_rejects` (13 codes), `test_submit_minus_2013_is_not_a_documented_reject_for_a_write` |
| Error table, cancel | `test_cancel_uncertain_outcomes_raise_uncertain`, `test_cancel_documented_4xx_codes_are_definitive_rejects` (13 codes + -2013) |
| Post-cancel ground truth / inconclusive | `test_cancel_returns_the_post_cancel_ground_truth_including_partial_fills`, `test_cancel_acknowledged_but_lookup_inconclusive_is_uncertain` |
| `-2013` -> None + WARNING with code; never `VenueOrderNotFoundError` | `test_lookup_minus_2013_is_none_with_a_warning_carrying_the_code`, `test_lookup_never_raises_order_not_found`, `test_any_inconclusive_lookup_is_none_and_logged`, `test_lookup_permission_error_logs_the_venue_message` |
| Factory default v2 / legacy / invalid | `test_factory_defaults_to_v2`, `test_factory_legacy_selects_the_legacy_adapters`, `test_factory_rejects_unknown_versions`, `test_factory_passes_client_kwargs_through` |
| 5 composition points | `test_resolve_unknown_and_reconcile_default_to_v2_and_honour_legacy`, `test_the_console_builds_its_client_through_the_env_selected_factory`, `test_the_trader_composes_the_env_selected_venue_and_reader` (integration). `reconcile.py` and `read_only_smoke.py` are a one-line `make_read_client(api_key, secret_key)` change with no dedicated test (their existing tests stay green; both read `os.environ`). |
| No withdraw/capital/fiat | `test_module_has_no_withdraw_capital_or_fiat_surface`, `test_the_read_client_is_a_read_only_client_with_no_write_method` |
| Runtime import closure / research firewall | `tests/architecture/test_research_write_firewall.py` (now also forbids `indodax_v2`), `tests/unit/lab/models/test_runtime_import_closure.py` green |

## Error mapping as implemented (submit and cancel)

Checked in this order, one HTTP call, never retried:

| Condition | Result |
|---|---|
| `requests.Timeout` | `UncertainVenueSubmissionError` (`*_TIMEOUT`) |
| any other `requests.RequestException` | `UncertainVenueSubmissionError` (`*_TRANSPORT_ERROR`) |
| HTTP >= 500 | `UncertainVenueSubmissionError` |
| body not JSON / not an object | `UncertainVenueSubmissionError` |
| HTTP 4xx, code in {-1002, -1003, -1016, -1021, -1022, -1102, 1109, -1111, -1121, -1130, -2010, -2014, -2015} (cancel: also -2013) | `VenueRejectError("<ACTION>_REJECT:<code>:<msg>")` |
| HTTP 4xx, code -1000 / -1001, undocumented code, or no parseable code | `UncertainVenueSubmissionError` |
| HTTP 2xx without `orderId` | `UncertainVenueSubmissionError` |
| submit 2xx with an `orderId` that fails normalization (other symbol) | `UncertainVenueSubmissionError` |

Lookups (`get_order*`): any `VenueReadError` (incl. -2013, 4xx, 5xx, transport, parse) -> `None` + WARNING that carries the venue `code=`/`message=`. Reads retry 5xx/429 up to 3 attempts (inherited read logic), writes never.

## Commands run

- Focused: `pytest -q -p no:warnings tests/unit/lab/execution/test_indodax_v2.py` -> 100 passed.
- Affected suites: `tests/unit/lab/execution tests/unit/lab/cli tests/architecture tests/security tests/unit/lab/models/test_runtime_import_closure.py tests/integration/lab/test_production_live_trader.py tests/integration/lab/api tests/integration/lab/test_runtime_adapters.py tests/unit/lab/control` -> 765 passed, exit 0.
- `ruff check src/indodax_lab/execution tests/unit/lab/execution/test_indodax_v2.py src/indodax_lab/cli/reconcile.py src/indodax_lab/cli/resolve_unknown.py src/indodax_lab/runtimes/production tests/architecture/test_research_write_firewall.py tests/integration/lab/test_production_live_trader.py` -> all checks passed.
- `ruff check src tests --select=E9,F63,F7,F82` -> all checks passed. `python -m compileall -q src` -> exit 0.
- Full suite `pytest -q -p no:warnings`: 3523 passed, 7 skipped (Windows symlink//proc skips), exit 0, 466 s. Baseline before the change: 3422 passed, 7 skipped (+101 new tests).

TDD note: the tests were written before the module, but the first run was against the finished module (the module did not exist before, so RED was an ImportError by construction); three test-side mistakes were then corrected (`OmsOrder` validation vs `model_copy`, an uncheckable cancel case).

## Known limits and flags for the reviewer

1. **Response shapes are not in the CR.** Verified facts only cover account, error bodies and id forms. Assumed and unverified against a live response: `openOrders` is a bare list or `{"data": [...]}`; `GET/POST/DELETE /order` return a bare object (or `{"data": {...}}`) with `orderId`; order rows carry `symbol`, `side`, `type`, `status`, `price`, `origQty` (or `oriQty`), `executedQty`, `submitTime`, `clientOrderId`. A different shape makes lookups return `None` (UNKNOWN stays UNKNOWN, WARNING logged) and `get_open_orders` raise `VenueProtocolError` (reconciliation blocks): fail-closed. The owner's read-only smoke after deploy is the check.
2. `get_trade_fills(order_id=...)` forwards the id as given. The venue filters by the FULL id (`btcidr-limit-6423`), the canonical id is numeric. No caller passes `order_id` today (fills are fetched by time window).
3. `client_order_id` is sent as is. v2 limits it to 36 chars of `[A-Za-z0-9_-]`; current generators (`c-<strategy>_<pair>_<epoch>`, `cl_<hex12>`, `x<hex15>`) comply. A violating id would come back as a definitive 1109 reject.
4. Cancel treats a 2xx without `orderId` as uncertain (CR table applied literally); the ground-truth lookup afterwards is skipped in that case because the exception is raised first.
5. `control_plane.py` (read-only API process) now imports `indodax_v2`, which imports the legacy `indodax_trading` module (write-capable classes are imported, never instantiated; the console still refuses trading credentials). Follows from the CR placing the factory in `indodax_v2.py` and from the venue subclassing the legacy one (the isinstance gates).
6. Not switched (outside the CR's list of 5): `scripts/g5_view_only_smoke.py` (`build_client`) and `scripts/dev_server.py` still construct the legacy read client directly; `tests/unit/lab/cli/test_g5_smoke.py` fakes legacy responses. Use `execution.read_only_smoke` for the v2 smoke.
7. The legacy read-only client's `_legacy_view_call` stays inherited on the v2 read client but is unreachable from any v2 method.
8. CR text says env `INDODAX_API_VERSION` any other value -> `ValueError`; empty string is treated as unset (default v2).


## Fix cycle 1 (review `PM-11-REVIEW.md`, SHA reviewed `10b58e0`)

Tests were written first and run RED against `10b58e0` for the behavior reasons below (27 failures, e.g. `INVALID_TIMESTAMP:submitTime`, `message=request_failed`, "Exceeded 30 redirects", numeric id accepted by `get_trade_fills`, writer module present in `sys.modules`), then the code was changed. The invented fixtures were replaced by the addendum's real shapes (`_order_row` = GET /order and openOrders with int `orderId`, `time`, `stopPrice`, `origQty`, `fullOrderId`; `_history_row` = histories with full id, `oriQty`, `submitTime`, `finishTime`).

| Finding | Change | Tests |
|---|---|---|
| R1 Critical | `IndodaxV2ReadClient._parse_v2_order`: `submitTime` falls back to `time`; int `orderId` accepted; histories shape still parsed | `test_order_router_cancel_reaches_cancelled_with_the_real_get_shape`, `test_order_router_resolves_unknown_with_the_real_get_shape[CANCELLED/NEW]`, `test_resolve_unknown_by_client_id_with_the_real_get_shape`, `test_cli_mark_cancelled_succeeds_when_the_v2_venue_shows_it_cancelled`, `test_open_orders_row_with_time_and_int_order_id_parses`, `test_a_row_with_neither_submit_time_nor_time_is_a_protocol_error`, plus every get/open-order/cancel ground-truth test now on the real fixtures |
| R2 Important | `_error_text()` = `msg` or `error`, used by the read client's `_raise_api_error` (lookup WARNING) and by `_write` (reject and uncertain messages, log line) | `test_lookup_warning_carries_the_error_key_text`, `test_submit_reject_carries_the_error_key_text`, `test_cancel_reject_carries_the_error_key_text`, `test_an_uncertain_4xx_still_names_the_venue_text`, `test_msg_wins_over_error_when_both_are_present` |
| R6 | writes pass `allow_redirects=False`; a 3xx on a write is `UncertainVenueSubmissionError` (`*_REDIRECT_<n>`); on a read a 3xx is `VenueReadError`, and the read client sets `session.max_redirects = 0` so a real `Session` raises instead of following | `test_writes_pass_allow_redirects_false`, `test_a_redirect_on_a_write_is_uncertain_even_with_a_body[301/302/307/308]`, `test_a_redirect_on_a_read_is_a_read_error`, `test_a_real_session_never_follows_a_redirect_on_reads_or_writes` (real `requests.Session` with a stub 302 adapter, no network) |
| R5 | venue moved to `indodax_v2_trading.py`; `make_trading_venue` imports it (and the legacy venue) lazily; `indodax_v2.py` imports only `indodax_readonly` at load. Firewall test now lists both writer modules | `test_read_only_processes_and_the_read_factory_do_not_import_a_writer` (fresh interpreter: control_plane, cli.reconcile, cli.resolve_unknown, read_only_smoke and both `make_read_client` branches leave `indodax_trading` and `indodax_v2_trading` out of `sys.modules`); `tests/architecture/test_research_write_firewall.py` |
| R3 | `get_trade_fills(order_id=<numeric>)` raises `ValueError("ORDER_ID_FILTER_NEEDS_THE_FULL_ORDER_ID")` before any HTTP; a full id is sent as is | `test_trade_fills_refuses_a_numeric_order_id_and_sends_a_full_one` |
| R4 | `_canonical_order_id`: number = last dash part (`isdecimal`), prefix symbol checked against the pair, a non-empty type required | `test_a_full_id_with_a_dashed_type_normalises_and_a_foreign_one_is_refused` |
| R7 | `_lookup` also catches `ValueError` (invalid pair): `None` + WARNING, as the legacy venue never raised. `_signed_request()` on the read client now builds the signed GET/DELETE/POST (`_get` and `_write` share it; `_v2_get` stays inherited from the legacy module, untouched) | `test_a_lookup_with_an_invalid_pair_is_none_not_an_exception`; the existing signing tests cover the shared builder |
| R8, R9 | backlog per the orchestrator (scripts still on the legacy read client; RED was observed this cycle) | - |

Other effects: flag 5 above is resolved (read-only processes no longer import the writer), flag 2 is resolved (R3), flag 1 is partly resolved: get/openOrders/histories/myTrades/error shapes now follow the CR addendum; the shape of the create (POST) and cancel (DELETE) success bodies is still only assumed to carry `orderId`.

Commands (fix cycle): `pytest -q -p no:warnings tests/unit/lab/execution/test_indodax_v2.py tests/architecture tests/unit/lab/cli tests/unit/lab/models/test_runtime_import_closure.py` + the trader composition test -> 211 passed; strict `ruff check` on `src/indodax_lab/execution`, `cli/reconcile.py`, `cli/resolve_unknown.py`, `runtimes/production`, the touched tests -> clean; full suite `pytest -q -p no:warnings` 3546 passed, 7 skipped (same Windows skips), exit 0, 483 s; `compileall -q src` exit 0; `ruff check src tests --select=E9,F63,F7,F82` clean.
