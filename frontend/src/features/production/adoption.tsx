import { useState } from "react";
import { Notice } from "../../components/Notice";
import { Checkbox, Input, Table } from "@cloudflare/kumo";
import { CheckCircle, HandCoins, XCircle } from "@phosphor-icons/react";
import { Button } from "../../components/Button";
import { postAdoptionDecide, postAdoptionPropose } from "../../api/client";
import type {
  AdoptionAssetView,
  AdoptionDecideRequest,
  AdoptionProposalView,
  AdoptionProposeRequest,
  AdoptionView,
  BalanceView,
} from "../../api/types";
import { formatWitaTimestamp } from "../../app/time";
import { isPositiveDecimal, QUOTE_CURRENCIES, type WorkflowControls } from "./workflowTypes";

type Row = { selected: boolean; strategy: string; quantity: string | null; mark: string };

const orUnavailable = (value: string | null) => value ?? "UNAVAILABLE";

function AssetsTable({ assets, caption }: { assets: AdoptionAssetView[]; caption: string }) {
  return (
    <div className="table-scroll">
      <Table className="read-table">
        <caption className="sr-only">{caption}</caption>
        <Table.Header>
          <Table.Row>
            <Table.Head>Pair</Table.Head>
            <Table.Head>Strategy</Table.Head>
            <Table.Head className="numeric">Quantity</Table.Head>
            <Table.Head className="numeric">Baseline price</Table.Head>
            <Table.Head>Cost basis</Table.Head>
          </Table.Row>
        </Table.Header>
        <Table.Body>
          {assets.map((asset) => (
            <Table.Row key={asset.pair}>
              <Table.Cell>{asset.pair.toUpperCase()}</Table.Cell>
              <Table.Cell>{asset.strategy_id}</Table.Cell>
              <Table.Cell className="numeric">{asset.quantity}</Table.Cell>
              <Table.Cell className="numeric">{orUnavailable(asset.baseline_price)}</Table.Cell>
              <Table.Cell>
                {asset.cost_basis === null ? (
                  <span className="badge-chip badge-unknown">UNKNOWN BASIS</span>
                ) : (
                  `${asset.cost_basis} · ${asset.cost_basis_validity}`
                )}
              </Table.Cell>
            </Table.Row>
          ))}
        </Table.Body>
      </Table>
    </div>
  );
}

function PendingProposal({
  proposal,
  stale,
  release,
  controls,
}: {
  proposal: AdoptionProposalView;
  stale: boolean;
  release: string;
  controls: WorkflowControls;
}) {
  const { run, reasonReady, busy } = controls;

  function decide(decision: "APPROVE" | "REJECT") {
    run(
      decision === "APPROVE" ? "ADOPTION_APPROVE" : "ADOPTION_REJECT",
      (requestId, reason) => {
        const payload: AdoptionDecideRequest = {
          request_id: requestId,
          reason,
          expected_revision: proposal.snapshot_revision,
          proposal_id: proposal.proposal_id,
          decision,
          proposal_hash: proposal.proposal_hash,
          release_ref: release.trim() || null,
        };
        return postAdoptionDecide(payload);
      },
      <p className="impact">
        {decision === "APPROVE"
          ? `Commits durable strategy ownership for ${proposal.adopted_assets.length} asset(s) exactly as reviewed (hash ${proposal.proposal_hash.slice(0, 12)}…). The backend re-reads the account and open orders first and blocks if they changed.`
          : `Rejects proposal ${proposal.proposal_id}. No ownership is created.`}
      </p>,
    );
  }

  return (
    <article className="proposal-block" aria-label={`Adoption proposal ${proposal.proposal_id}`}>
      <dl className="kv">
        <dt>Proposal</dt>
        <dd>{proposal.proposal_id}</dd>
        <dt>Account snapshot · WITA</dt>
        <dd>{formatWitaTimestamp(proposal.snapshot_server_time)}</dd>
        <dt>Snapshot revision</dt>
        <dd>{proposal.snapshot_revision}</dd>
        <dt>Total account exposure</dt>
        <dd>{proposal.total_account_exposure} IDR</dd>
        <dt>Binding hash</dt>
        <dd><code>{proposal.proposal_hash}</code></dd>
      </dl>
      {stale && (
        <Notice tone="warn" role="alert">
          <strong>STALE</strong> · the adoption revision moved after this proposal. Propose again before approving.
        </Notice>
      )}
      <h4>Assets to adopt</h4>
      <AssetsTable assets={proposal.adopted_assets} caption="Assets to adopt" />
      {proposal.unadopted_assets.length > 0 && (
        <>
          <h4>Remaining unadopted holdings</h4>
          <div className="table-scroll">
            <Table className="read-table">
              <Table.Header>
                <Table.Row>
                  <Table.Head>Asset</Table.Head>
                  <Table.Head className="numeric">Quantity</Table.Head>
                  <Table.Head className="numeric">Mark price</Table.Head>
                  <Table.Head className="numeric">Exposure</Table.Head>
                </Table.Row>
              </Table.Header>
              <Table.Body>
                {proposal.unadopted_assets.map((asset) => (
                  <Table.Row key={asset.asset}>
                    <Table.Cell>{asset.asset.toUpperCase()}</Table.Cell>
                    <Table.Cell className="numeric">{asset.total_qty}</Table.Cell>
                    <Table.Cell className="numeric">
                      {asset.mark_price ?? <span className="badge-chip badge-unknown">UNAVAILABLE MARK</span>}
                    </Table.Cell>
                    <Table.Cell className="numeric">{asset.exposure_notional}</Table.Cell>
                  </Table.Row>
                ))}
              </Table.Body>
            </Table>
          </div>
        </>
      )}
      <div className="command-actions">
        <Button variant="primary" onClick={() => decide("APPROVE")} disabled={busy || !reasonReady || stale}>
          <CheckCircle size={15} /> Approve Adoption
        </Button>
        <Button variant="secondary" onClick={() => decide("REJECT")} disabled={busy || !reasonReady}>
          <XCircle size={15} /> Reject Adoption
        </Button>
      </div>
    </article>
  );
}

export function AdoptionWorkflow({
  adoption,
  balances,
  controls,
}: {
  adoption: AdoptionView;
  balances: BalanceView[];
  controls: WorkflowControls;
}) {
  const { run, reasonReady, busy } = controls;
  const [rows, setRows] = useState<Record<string, Row>>({});
  const [release, setRelease] = useState("");

  if (adoption.evidence.status !== "AVAILABLE" || adoption.revision === null) {
    return (
      <section className="command-card" aria-label="Portfolio adoption">
        <h3>Portfolio adoption</h3>
        <Notice tone="info" role="status">
          <strong>Adoption authority unavailable</strong> · {adoption.evidence.reason ?? "no reason reported"}. Existing account assets cannot be assigned until it is configured.
        </Notice>
      </section>
    );
  }
  const revision = adoption.revision;

  const holdings = balances.filter(
    (balance) => !QUOTE_CURRENCIES.has(balance.currency.toLowerCase()) && isPositiveDecimal(balance.available),
  );
  const rowFor = (balance: BalanceView): Row =>
    rows[balance.currency] ?? { selected: false, strategy: "", quantity: null, mark: "" };
  const patch = (currency: string, base: Row, change: Partial<Row>) =>
    setRows({ ...rows, [currency]: { ...base, ...change } });

  const chosen = holdings.filter((balance) => rowFor(balance).selected);
  const valid =
    chosen.length > 0 &&
    chosen.every((balance) => {
      const row = rowFor(balance);
      const quantity = row.quantity ?? balance.available;
      return (
        row.strategy.trim() !== "" &&
        isPositiveDecimal(quantity) &&
        Number(quantity) <= Number(balance.available) &&
        isPositiveDecimal(row.mark)
      );
    });

  function propose() {
    const assignments = chosen.map((balance) => {
      const row = rowFor(balance);
      return {
        pair: `${balance.currency.toLowerCase()}_idr`,
        asset: balance.currency.toLowerCase(),
        strategy_id: row.strategy.trim(),
        quantity: row.quantity ?? balance.available,
      };
    });
    const marks = Object.fromEntries(
      chosen.map((balance) => [`${balance.currency.toLowerCase()}_idr`, rowFor(balance).mark]),
    );
    run(
      "ADOPTION_PROPOSE",
      (requestId, reason) => {
        const payload: AdoptionProposeRequest = {
          request_id: requestId,
          reason,
          expected_revision: revision,
          assignments,
          mark_prices: marks,
        };
        return postAdoptionPropose(payload);
      },
      <p className="impact">
        Reads the live account and open orders, then records a reviewable proposal. Nothing is owned until it is approved. Mark prices you enter become the adoption baseline.
      </p>,
    );
  }

  return (
    <section className="command-card" aria-label="Portfolio adoption">
      <h3>Portfolio adoption</h3>
      <p className="muted">
        Assign existing account holdings to a strategy. Proposals are bound to an exact account snapshot and hash; approval re-checks the account. Adoption revision {revision}.
      </p>

      {adoption.pending_proposals.length > 0 && (
        <>
          <label className="field">
            <span>Release reference (optional)</span>
            <Input
              aria-label="Release reference for adoption approval"
              value={release}
              onChange={(event) => setRelease(event.target.value)}
            />
          </label>
          {adoption.pending_proposals.map((proposal) => (
            <PendingProposal
              key={proposal.proposal_id}
              proposal={proposal}
              stale={proposal.snapshot_revision !== revision}
              release={release}
              controls={controls}
            />
          ))}
        </>
      )}

      {holdings.length > 0 ? (
        <>
          <h4>Propose adoption</h4>
          <div className="table-scroll">
            <Table className="read-table">
              <Table.Header>
                <Table.Row>
                  <Table.Head>Adopt</Table.Head>
                  <Table.Head>Asset</Table.Head>
                  <Table.Head className="numeric">Available</Table.Head>
                  <Table.Head>Strategy</Table.Head>
                  <Table.Head className="numeric">Quantity</Table.Head>
                  <Table.Head className="numeric">Mark price (IDR)</Table.Head>
                </Table.Row>
              </Table.Header>
              <Table.Body>
                {holdings.map((balance) => {
                  const row = rowFor(balance);
                  const code = balance.currency.toUpperCase();
                  return (
                    <Table.Row key={balance.currency}>
                      <Table.Cell>
                        <Checkbox
                          aria-label={`Adopt ${code}`}
                          checked={row.selected}
                          onCheckedChange={(checked) => patch(balance.currency, row, { selected: checked })}
                        />
                      </Table.Cell>
                      <Table.Cell>{code}</Table.Cell>
                      <Table.Cell className="numeric">{balance.available}</Table.Cell>
                      <Table.Cell>
                        <Input
                          aria-label={`Strategy for ${code}`}
                          value={row.strategy}
                          disabled={!row.selected}
                          onChange={(event) => patch(balance.currency, row, { strategy: event.target.value })}
                        />
                      </Table.Cell>
                      <Table.Cell className="numeric">
                        <Input
                          aria-label={`Quantity for ${code}`}
                          inputMode="decimal"
                          value={row.quantity ?? balance.available}
                          disabled={!row.selected}
                          onChange={(event) => patch(balance.currency, row, { quantity: event.target.value })}
                        />
                      </Table.Cell>
                      <Table.Cell className="numeric">
                        <Input
                          aria-label={`Mark price for ${code}`}
                          inputMode="decimal"
                          value={row.mark}
                          disabled={!row.selected}
                          onChange={(event) => patch(balance.currency, row, { mark: event.target.value })}
                        />
                      </Table.Cell>
                    </Table.Row>
                  );
                })}
              </Table.Body>
            </Table>
          </div>
          <div className="command-actions">
            <Button variant="secondary" onClick={propose} disabled={busy || !reasonReady || !valid}>
              <HandCoins size={15} /> Propose Adoption
            </Button>
          </div>
        </>
      ) : (
        <p className="muted">No non-quote account holdings with an available balance were reported.</p>
      )}

      {adoption.owned_assets.length > 0 && (
        <>
          <h4>Adopted assets under strategy ownership</h4>
          <AssetsTable assets={adoption.owned_assets} caption="Adopted assets" />
          {adoption.latest_adoption_id && (
            <p className="muted">
              Latest adoption {adoption.latest_adoption_id}
              {adoption.latest_approved_at ? ` · ${formatWitaTimestamp(adoption.latest_approved_at)} WITA` : ""}
              {adoption.latest_release_ref ? ` · release ${adoption.latest_release_ref}` : ""}
            </p>
          )}
        </>
      )}
    </section>
  );
}
