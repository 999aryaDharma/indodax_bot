# ADR-011 (ACCEPTED 2026-10-05 by owner): several agents on one pair in Production Main

Status: **ACCEPTED 2026-10-05 (owner: "Terima").** Approved path: Option B
(shared pair, one open position at a time) as the first step; Option C only
with later evidence. ADR-010 exclusive ownership stays in force until the
multi-pair runtime program lands (with independent review).

**Implemented (verified 2026-12-08):** the live trader (`runtimes/production/live.py`) gives a
pair to the agent whose entry fills (`book.owners`), refuses other agents `PAIR_OCCUPIED`
while a proposal, order or position holds it, runs only the owner's exit rules, and frees
the pair on close. Release specs need unique agent ids, not unique pairs. Evidence:
`test_two_agents_share_a_pair_first_filled_owns_it_and_only_the_owner_exits`.

## Context

The owner wants Production Main to run many agents, some on the same pair, each with a different stack (TA, TA+ML, TA+DL, TA+ML+DL), all looking for entries 24/7. ADR-010 rejected overlapping ownership because it needs sub-position and fill arbitration, and because per-agent wallets would create competing financial authorities.

The console already lists agents per pair and shows several agents under one pair (demo and sandbox), so the UI is ready. The unresolved part is financial.

## What has to be decided

1. **Position attribution.** One account holds one BTC balance. Which agent owns which quantity? Options: (a) FIFO lots tagged by the originating agent; (b) per-agent virtual sub-ledger inside the single account ledger; (c) forbid overlapping *open* positions (agents may share a pair but only one may hold at a time).
2. **Fill arbitration.** When two agents want to buy at once: first-come, priority by qualification score, or net the orders into one.
3. **Exit authority.** Does each agent exit only its own lots, and what happens to the stop loss of a lot after its agent is drained or halted?
4. **Risk.** Per-pair and per-agent caps on top of the shared-pool risk (ADR-010 forbids fixed capital quotas per agent).
5. **Approvals.** One approval per agent order, or per net order? The approval already carries the agent id and plan.

## Options

| Option | Summary | Cost |
|---|---|---|
| A. Keep exclusive ownership | Several candidates per pair compete in Research; only the winner holds the pair in Production | No code change; matches ADR-010 and the tournament idea |
| B. Shared pair, one open position at a time (1c) | Any qualified agent may enter when the pair is flat; it then owns the position until flat | Small lifecycle change (ownership becomes per position, not per pair); no sub-ledger |
| C. Shared pair with lot tagging (1a) | Agents hold concurrent positions; exits are lot-bound | Large: ledger lots, partial fills, reconciliation by lot, draining semantics |

## Recommendation

B as the first step: it delivers "many agents on one pair" with the smallest authority change and keeps a single unambiguous owner of each open position, which is what reconciliation and draining already assume. Move to C only if concurrent positions are needed after evidence from B. A remains the safe default until the owner decides.

## Consequences if accepted

New sprint(s) with independent review for the lifecycle/ledger change; `register_strategy` and drain/transfer semantics change; the agents read model gains a per-position owner. No change to Research.
