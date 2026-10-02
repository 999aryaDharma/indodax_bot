import { afterEach, describe, expect, it, vi } from "vitest";
import { getResearchCollection, getResearchCoverage, getResearchDetail, getTournamentLeaderboard, researchCollections } from "./research";
// Synthetic TEST ONLY fixtures shaped by research_api.py and test_research_read_api.py.
const item = { id: "id/a ?", status: "ACTIVE", digest: "a".repeat(64), metrics: { equity: "10000000000000.00000000001", sharpe_ratio: null } };
const respond = (data: unknown, status = "AVAILABLE") => vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ status, data }))));
afterEach(() => vi.unstubAllGlobals());
describe("Research reads", () => {
  it.each(["models", "pipelines"] as const)("accepts explicit absent artifact identity for unregistered %s rows", async collection => {
    const row = { id: "draft@local", status: "DRAFT", artifact_ref: null, verified: null };
    respond({ collection, items: [row], next_cursor: null, total_count: 1 });
    expect((await getResearchCollection(collection)).data?.items[0]).toEqual(row);
    respond({ ...row, artifact_ref: { sha256: "bad" } });
    await expect(getResearchDetail(collection, row.id)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
  it.each(["1E-8", "0E-8", "-1.2300e+12", "+.125E-3", "1E+9999"])("preserves finite Decimal syntax %s", async equity => {
    respond({ ...item, metrics: { equity } }); expect((await getResearchDetail("datasets", item.id)).data?.metrics).toEqual({ equity });
  });
  it.each(["NaN", "sNaN", "Infinity", "-Infinity", "1E", "1e--2"])("rejects nonfinite or malformed Decimal %s", async equity => {
    respond({ ...item, metrics: { equity } }); await expect(getResearchDetail("datasets", item.id)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
  it("binds legacy coverage to requested dataset", async () => {
    respond({ dataset_id: "wrong", requested_start: "2026-01-01T00:00:00Z", requested_end: "2026-06-01T00:00:00Z", per_pair: {}, top_exclusions: [] });
    await expect(getResearchCoverage("requested")).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
  it("binds canonical versioned lookup coverage to exact artifact identity", async () => {
    const artifact_ref = { kind: "dataset", id: "dataset@alpha%é", version: "v@2", sha256: "b".repeat(64), schema_version: "v1" };
    const lookup = `artifact@${Buffer.from(artifact_ref.id).toString("base64url")}@${Buffer.from(artifact_ref.version).toString("base64url")}@${artifact_ref.sha256}`;
    const coverage = { dataset_id: artifact_ref.id, artifact_ref, requested_start: "2026-01-01T00:00:00Z", requested_end: "2026-06-01T00:00:00Z", per_pair: {}, top_exclusions: null };
    respond(coverage); expect((await getResearchCoverage(lookup)).data).toEqual(coverage);
    for (const wrong of [{ ...coverage, dataset_id: "wrong" }, { ...coverage, artifact_ref: { ...artifact_ref, version: "v@1" } }, { ...coverage, artifact_ref: { ...artifact_ref, sha256: "a".repeat(64) } }, { ...coverage, artifact_ref: { ...artifact_ref, id: "other" } }, { ...coverage, artifact_ref: { ...artifact_ref, kind: "model" } }, { ...coverage, artifact_ref: undefined }]) {
      respond(wrong); await expect(getResearchCoverage(lookup)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
    }
    for (const invalid of [`artifact@bad%ZZ@v@${artifact_ref.sha256}`, `${lookup}=`, `artifact@${Buffer.from(artifact_ref.id).toString("base64url")}=@${Buffer.from(artifact_ref.version).toString("base64url")}@${artifact_ref.sha256}`]) {
      respond(coverage); await expect(getResearchCoverage(invalid)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
    }
  });
  it("validates durable dataset coverage and exact artifact identity", async () => {
    const artifact_ref = { kind: "dataset", id: "dataset-1", version: "v1", sha256: "a".repeat(64), schema_version: "v1" };
    const coverage = { dataset_id: "ds-1", artifact_ref, requested_start: "2026-01-01T00:00:00Z", requested_end: "2026-06-01T00:00:00Z", per_pair: { btc_idr: { actual_start: "2026-01-01T00:00:00Z", actual_end: "2026-06-01T00:00:00Z", bar_count: 995, duplicate_count: 0, missing_intervals: [["2026-01-02T00:00:00Z", "2026-01-03T00:00:00Z"]], quality_report_ref: { ...artifact_ref, kind: "quality_report" } } }, top_exclusions: null, untracked_error_rate: null };
    respond(coverage); expect((await getResearchCoverage("ds-1")).data).toEqual(coverage);
    respond({ ...coverage, artifact_ref: { ...artifact_ref, sha256: "bad" } }); await expect(getResearchCoverage("ds-1")).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
    respond({ ...coverage, per_pair: { btc_idr: { missing_intervals: [["2026-02-01T00:00:00Z", "2026-01-01T00:00:00Z"]] } } }); await expect(getResearchCoverage("ds-1")).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
  it.each(researchCollections)("uses bounded Research GET for %s", async collection => {
    respond({ collection, items: [item], next_cursor: "a/b ?", total_count: 1 });
    const controller = new AbortController();
    const result = await getResearchCollection(collection, "a/b ?", controller.signal);
    expect(fetch).toHaveBeenCalledWith(`/api/v1/research/${collection}?limit=50&cursor=a%2Fb%20%3F`, expect.objectContaining({ method: "GET", signal: controller.signal, credentials: "omit", cache: "no-store" }));
    expect(result.data?.items[0]).toEqual(item);
  });
  it("encodes detail and coverage IDs, retaining exact evidence", async () => {
    respond(item);
    expect((await getResearchDetail("candidates", item.id)).data).toEqual(item);
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/candidates/id%2Fa%20%3F", expect.anything());
    respond({ dataset_id: item.id, requested_start: "2026-01-01T00:00:00Z", requested_end: "2026-06-01T00:00:00Z", per_pair: { btc_idr: { requested_bars: 1000, actual_bars: 995, missing: 5 } }, top_exclusions: [] });
    expect((await getResearchCoverage(item.id)).data?.per_pair.btc_idr.missing).toBe(5);
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/coverage/id%2Fa%20%3F", expect.anything());
  });
  it.each([{ collection: "datasets", items: {}, next_cursor: null, total_count: 0 }, { collection: "models", items: [], next_cursor: null, total_count: 0 }, { collection: "datasets", items: [{ id: 3 }], next_cursor: null, total_count: 1 }, { collection: "datasets", items: [item], next_cursor: 42, total_count: 1 }, { collection: "datasets", items: [item], next_cursor: null, total_count: -1 }])("rejects malformed lists", async data => {
    respond(data); await expect(getResearchCollection("datasets")).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
  it("rejects consumed malformed metadata and numeric Decimal evidence", async () => {
    respond({ ...item, metadata: { source: {} } }); await expect(getResearchDetail("datasets", item.id)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
    respond({ ...item, metrics: { equity: 1.5 } }); await expect(getResearchDetail("datasets", item.id)).rejects.toMatchObject({ code: "INVALID_RESPONSE" });
  });
  it("supports experiment_id details and unavailable distinct from empty", async () => {
    respond({ experiment_id: "exp-1", status: "DRAFT", metadata: {}, metrics: {} }); expect((await getResearchDetail("experiments", "exp-1")).status).toBe("AVAILABLE");
    respond(null, "UNAVAILABLE"); expect((await getResearchCollection("datasets")).status).toBe("UNAVAILABLE");
    respond({ collection: "datasets", items: [], next_cursor: null, total_count: 0 }); expect((await getResearchCollection("datasets")).data?.items).toEqual([]);
  });
  it("rejects unknown collections before network and sanitizes failures", async () => {
    respond(null); await expect(getResearchCollection("production" as never)).rejects.toMatchObject({ code: "UNKNOWN_COLLECTION" }); expect(fetch).not.toHaveBeenCalled();
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response('{"detail":"SECRET"}', { status: 404 })));
    await expect(getResearchDetail("datasets", "missing")).rejects.toMatchObject({ code: "NOT_FOUND", message: "Research record was not found." });
  });
  it("preserves abort rejection", async () => {
    const error = new DOMException("Aborted", "AbortError"); vi.stubGlobal("fetch", vi.fn().mockRejectedValue(error));
    await expect(getResearchCollection("datasets")).rejects.toBe(error);
  });
  it("asks the server to resume a stalled experiment", async () => {
    const { recoverExperiment } = await import("./research");
    respond({ experiment_id: "exp-test", status: "RUNNING" });
    const res = await recoverExperiment("exp-test");
    expect(res.data?.status).toBe("RUNNING");
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/experiments/exp-test/recover", expect.objectContaining({ method: "POST" }));
  });

  it("executes durable experiment operations (validate, run, cancel, results, download)", async () => {
    const { validateExperiment, runExperiment, cancelExperiment, getExperimentResults, downloadExperimentArtifact } = await import("./research");

    // validate
    respond({ experiment_id: "exp-test", status: "VALIDATED" });
    const val = await validateExperiment("exp-test");
    expect(val.status).toBe("AVAILABLE");
    expect(val.data?.status).toBe("VALIDATED");
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/experiments/exp-test/validate", expect.objectContaining({ method: "POST" }));

    // run
    respond({ experiment_id: "exp-test", status: "SUCCESS" });
    const runRes = await runExperiment("exp-test");
    expect(runRes.status).toBe("AVAILABLE");
    expect(runRes.data?.status).toBe("SUCCESS");
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/experiments/exp-test/run?background=true", expect.objectContaining({ method: "POST" }));

    // cancel
    respond({ experiment_id: "exp-test", status: "CANCELLED" });
    const cancelRes = await cancelExperiment("exp-test", "USER_ABORT");
    expect(cancelRes.status).toBe("AVAILABLE");
    expect(cancelRes.data?.status).toBe("CANCELLED");
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/experiments/exp-test/cancel", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ reason: "USER_ABORT" }),
    }));

    // results
    const resultsData = {
      experiment_id: "exp-test",
      status: "SUCCESS",
      result_digest: "digest123",
      runtime_plan_digest: "plandigest456",
      artifact_path: "/tmp/exp.json",
      artifact_sha256: "a".repeat(64),
      children: [{ child_id: "c1", pair: "btc_idr", status: "SUCCESS", capital: "10000000", order_ids: ["ord-1"], error_message: null }],
    };
    respond(resultsData);
    const results = await getExperimentResults("exp-test");
    expect(results.status).toBe("AVAILABLE");
    expect(results.data?.children?.[0].pair).toBe("btc_idr");
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/experiments/exp-test/results", expect.objectContaining({ method: "GET" }));

    // download
    const artifactData = { schema_version: "v1", experiment: { id: "exp-test" }, runs: [] };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(artifactData))));
    const downloaded = await downloadExperimentArtifact("exp-test");
    expect(downloaded).toEqual(artifactData);
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/experiments/exp-test/download", expect.objectContaining({ method: "GET" }));
  });
  it("executes lifecycle API actions for candidates, agents, tournament, shadow, and promotions", async () => {
    const {
      transitionCandidate,
      startAgent,
      pauseAgent,
      recoverAgent,
      retireAgent,
      getTournamentLeaderboard,
      qualifyTournamentAgent,
      reconcilePortfolioShadow,
      exportPromotion,
    } = await import("./research");

    // candidate transition
    respond({ id: "cand-1", candidate_id: "cand-1", status: "SHADOW" });
    const trans = await transitionCandidate("cand-1", "ADMIT_TO_SHADOW", "test note");
    expect(trans.status).toBe("AVAILABLE");
    expect(trans.data?.status).toBe("SHADOW");
    expect(fetch).toHaveBeenCalledWith(
      "/api/v1/research/candidates/cand-1/transition",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ event: "ADMIT_TO_SHADOW", note: "test note" }),
      })
    );

    // agent lifecycle
    respond({ id: "agent-1", agent_id: "agent-1", status: "RUNNING" });
    const startRes = await startAgent("agent-1");
    expect(startRes.status).toBe("AVAILABLE");
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/agents/agent-1/start", expect.objectContaining({ method: "POST" }));

    respond({ id: "agent-1", agent_id: "agent-1", status: "PAUSED" });
    const pauseRes = await pauseAgent("agent-1");
    expect(pauseRes.status).toBe("AVAILABLE");
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/agents/agent-1/pause", expect.objectContaining({ method: "POST" }));

    respond({ id: "agent-1", agent_id: "agent-1", status: "RUNNING" });
    const recRes = await recoverAgent("agent-1");
    expect(recRes.status).toBe("AVAILABLE");
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/agents/agent-1/recover", expect.objectContaining({ method: "POST" }));

    respond({ id: "agent-1", agent_id: "agent-1", status: "RETIRED" });
    const retRes = await retireAgent("agent-1");
    expect(retRes.status).toBe("AVAILABLE");
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/agents/agent-1/retire", expect.objectContaining({ method: "POST" }));

    // tournament leaderboard & qualify
    respond({
      cohort_id: "cohort-1",
      leaderboard: [{ agent_id: "agent-1", rank: 1, score: "1.2", is_qualified: true }],
      exclusions: [],
    });
    const lbRes = await getTournamentLeaderboard("cohort-1");
    expect(lbRes.status).toBe("AVAILABLE");
    expect(lbRes.data?.leaderboard).toHaveLength(1);
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/tournament/cohort-1/leaderboard", expect.objectContaining({ method: "GET" }));

    respond({ agent_id: "agent-1", qualified: true, rejection_reasons: [] });
    const qualRes = await qualifyTournamentAgent("agent-1");
    expect(qualRes.status).toBe("AVAILABLE");
    expect(qualRes.data?.qualified).toBe(true);
    expect(fetch).toHaveBeenCalledWith(
      "/api/v1/research/tournament/agents/agent-1/qualify",
      expect.objectContaining({ method: "POST" })
    );

    // portfolio shadow reconcile
    respond({ id: "run-1", run_id: "run-1", status: "ACTIVE", equity: "10000000" });
    const reconRes = await reconcilePortfolioShadow("run-1");
    expect(reconRes.status).toBe("AVAILABLE");
    expect(fetch).toHaveBeenCalledWith("/api/v1/research/portfolio-shadow/run-1/reconcile", expect.objectContaining({ method: "POST" }));

    // export promotion
    respond({
      request_id: "req-1",
      candidate_id: "cand-1",
      artifact_sha256: "c".repeat(64),
    });
    const expRes = await exportPromotion("req-1", "operator");
    expect(expRes.status).toBe("AVAILABLE");
    expect(expRes.data?.candidate_id).toBe("cand-1");
    expect(fetch).toHaveBeenCalledWith(
      "/api/v1/research/promotions/req-1/export",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ author: "operator" }),
      })
    );
  });
});

describe("durable tournament leaderboard shape", () => {
  it("maps the backend entries and excluded_entries onto the table the cohort drawer renders", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
      status: "AVAILABLE",
      data: {
        cohort_ref: { kind: "cohort", id: "c-1", version: "v1", sha256: "a".repeat(64) },
        entries: [{ rank: 1, agent_id: "a1", candidate_id: "c-a1", net_return: { value: "0.05", unit: "ratio", validity: "VALID", reason: null }, max_drawdown: { value: null, unit: "ratio", validity: "UNAVAILABLE", reason: "MARKS_UNAVAILABLE" }, win_rate: { value: "0.6", unit: "ratio", validity: "VALID", reason: null }, closed_trades_count: 7, forward_days: 12, qualified: false }],
        excluded_entries: [{ agent_id: "a9", candidate_id: "c-a9", reason: "DRAWDOWN_LIMIT_EXCEEDED" }],
      },
    }))));
    const result = await getTournamentLeaderboard("c-1");
    const row = result.data!.leaderboard[0];
    expect(row).toMatchObject({ agent_id: "a1", rank: 1, closed_trades: 7, forward_days: 12, is_qualified: false });
    expect(String(row.max_drawdown)).toContain("UNAVAILABLE");
    expect(String(row.max_drawdown)).toContain("MARKS_UNAVAILABLE");
    expect(String(row.win_rate)).toBe("0.6 ratio");
    expect(result.data!.exclusions).toEqual([{ agent_id: "a9", reason: "DRAWDOWN_LIMIT_EXCEEDED" }]);
  });
});
