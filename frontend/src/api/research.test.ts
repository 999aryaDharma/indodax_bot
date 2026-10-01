import { afterEach, describe, expect, it, vi } from "vitest";
import { getResearchCollection, getResearchCoverage, getResearchDetail, researchCollections } from "./research";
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
});
