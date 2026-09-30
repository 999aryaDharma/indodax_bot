# CR — Public Indodax market and bounded local shadow integration

Status: Owner-authorized scope; implementation admission pending contract/resource review.

## Authority and observed evidence

Owner permits direct Indodax public API reads, all-pair discovery, and existing-strategy shadow testing. No private credentials, real-money orders, running Production/ASUS changes or promotion are authorized. Shadow state must have an explicit isolated local Research root, lifecycle bounds and truthful experimental labels.

Read-only investigator observed unauthenticated GET `https://indodax.com/api/pairs`, HTTP200 at 2026-09-30T15:31:53.2941953Z: 474 pairs, 462 IDR and 12 USDT. This observation was not persisted as a source artifact and is not coverage, liquidity, trading availability or execution proof. Official public REST documentation: https://github.com/btcid/indodax-official-api-docs/blob/master/Public-RestAPI.md (documented public request ceiling 180/minute, to recheck before execution).

## Existing implementation and smallest missing integration

Reuse IndodaxCandleClient, WireStore, registered strategy components, CandidateRuntime, risk/cost policy and isolated agent stores. Add a thin catalogue/ticker adapter preserving exact bytes, receipt UTC, source SHA and returned identifiers. Then bind bounded public feed to eligible candidate shadow execution with duration/cycle/request caps, shared feed, graceful Windows shutdown and restart evidence. Do not rebuild engines or activate every catalogue pair.

Legacy run_shadow_bot.py is not a safe entrypoint as-is: it initializes default state, eagerly loads model paths, hardcodes BTC/ETH/SOL, and lacks explicit root/run bounds. CLI shadow replay defaults to no intents; AgentFactory default no-op and identity risk stage do not constitute a tested strategy/risk workflow. Correct composition is required before claiming execution.

## Gates and exclusions

Current cost configuration has evidence_verified=false; current-rate verification must not be copied from fixtures. IDR policy cannot apply to USDT. Unknown cost/model/coverage/warmup excludes execution with explicit reasons, not a substituted model, zero fee or fabricated qualification. All listed pairs may be discovered while only admitted eligible pairs run under resource limits. Optional models, heavy training, unbounded history downloads and all-pair WebSocket admission remain outside this corrective slice.

Current official announcement https://blog.indodax.com/penurunan-biaya-cfx-1-okt-2026/ (published2026-09-29, inspected2026-09-30) changes IDR CFX from0.0111% to0.00555% at2026-10-01 00:00WIB =2026-09-30T17:00Z =01:00WITA. Limit orders created before the boundary retain earlier costs. Current open-ended configured intervals need reviewed boundary handling; no verified flag has been changed. Public Help Center https://help.indodax.com/hc/en-us/articles/4416646599705-Details-of-Transaction-Fees-on-INDODAX gives Pro minimumRp25,000 but does not resolve exact API applicability/per-fill rounding. Unknown accounting details remain blocked for exact venue-equivalent execution proof.

Promotion still requires the frozen qualification gates, including at least90 days AND100 closed trades; a24h infrastructure soak does not establish strategy qualification. Public market observation proves neither authoritative portfolio nor real order behavior.

## Required admission and verification

Admit separate catalogue/coverage and bounded-shadow integration sprints with dependency/ownership contracts before code. Fake public transport and temporary roots prove malformed/duplicate identifiers,429/backoff/request caps, suspended/unsupported quote exclusions, closed-bar chronology, absent artifact/cost refusal, risk rejection, wallet isolation, deterministic termination and restart. Guarded Production feature tests use only the separately approved sandbox runtime/database. No private endpoint/credential path may be reachable from public collector or Research shadow composition.
