import React, { useState, useEffect } from "react";
import { WorkbenchEditor } from "./workbench";

export type ResearchCollection =
  | "workbench"
  | "datasets"
  | "strategies"
  | "models"
  | "pipelines"
  | "experiments"
  | "backtests"
  | "candidates"
  | "tournament"
  | "agents"
  | "portfolio-shadow"
  | "coverage";

export interface ResearchItem {
  id: string;
  name?: string;
  status: string;
  candidate_id?: string;
  candidate_digest?: string;
  namespace?: string;
  strategy_id?: string;
  score?: string;
  sharpe_ratio?: string | null;
  win_rate?: string | null;
  max_drawdown?: string | null;
  is_qualified?: boolean;
}

export function formatMetric(val: unknown): string {
  if (val === null || val === undefined || val === "") {
    return "N/A";
  }
  return String(val);
}

export const ResearchDashboard: React.FC = () => {
  const [collection, setCollection] = useState<ResearchCollection>("tournament");
  const [items, setItems] = useState<ResearchItem[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [cursorHistory, setCursorHistory] = useState<string[]>([]);
  const [selectedAgent, setSelectedAgent] = useState<ResearchItem | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  const fetchItems = async (col: ResearchCollection, cur: string | null) => {
    setLoading(true);
    setError(null);
    try {
      const targetCol = col === "workbench" ? "pipelines" : col;
      const url = `/research/${targetCol}?limit=20${cur ? `&cursor=${encodeURIComponent(cur)}` : ""}`;
      const res = await fetch(url);
      if (!res.ok) {
        throw new Error(`HTTP error ${res.status}`);
      }
      const json = await res.json();
      setItems(json.data?.items || []);
      setNextCursor(json.data?.next_cursor || null);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to fetch");
      setItems([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setCursor(null);
    setCursorHistory([]);
    setSelectedAgent(null);
    fetchItems(collection, null);
  }, [collection]);

  const handleNext = () => {
    if (nextCursor) {
      setCursorHistory((prev) => [...prev, cursor || ""]);
      setCursor(nextCursor);
      fetchItems(collection, nextCursor);
    }
  };

  const handlePrev = () => {
    if (cursorHistory.length > 0) {
      const prev = cursorHistory[cursorHistory.length - 1];
      setCursorHistory((history) => history.slice(0, -1));
      setCursor(prev || null);
      fetchItems(collection, prev || null);
    }
  };

  const collections: ResearchCollection[] = [
    "workbench",
    "tournament",
    "agents",
    "candidates",
    "datasets",
    "strategies",
    "models",
    "pipelines",
    "experiments",
    "backtests",
    "portfolio-shadow",
    "coverage",
  ];

  return (
    <div className="research-dashboard p-6 font-sans">
      <header className="mb-6 border-b pb-4">
        <h1 className="text-2xl font-bold tracking-tight">Research Workbench</h1>
        <p className="text-sm text-gray-500">
          Service-derived views with provenance and explicit qualification state.
        </p>
      </header>

      {/* Navigation Tabs */}
      <nav className="mb-6 flex flex-wrap gap-2" role="tablist">
        {collections.map((col) => (
          <button
            key={col}
            role="tab"
            aria-selected={collection === col}
            className={`px-3 py-1.5 text-sm font-medium rounded-md transition-colors ${
              collection === col
                ? "bg-blue-600 text-white"
                : "bg-gray-100 text-gray-700 hover:bg-gray-200"
            }`}
            onClick={() => setCollection(col)}
          >
            {col}
          </button>
        ))}
      </nav>

      {/* Workbench Visual & Form Editor */}
      {(collection === "workbench" || collection === "pipelines") && (
        <div className="mb-6">
          <WorkbenchEditor />
        </div>
      )}

      {/* Error and Loading indicators */}
      {error && (
        <div className="mb-4 p-3 bg-red-50 border border-red-200 text-red-700 rounded-md text-sm">
          {error}
        </div>
      )}
      {loading && <div className="text-sm text-gray-400 mb-4">Loading research records...</div>}

      {/* Main Table */}
      <div className="border rounded-md overflow-hidden bg-white shadow-sm mb-4">
        <table className="w-full text-left text-sm" role="table">
          <thead className="bg-gray-50 border-b text-gray-600 font-medium">
            <tr>
              <th className="p-3">ID / Identifier</th>
              <th className="p-3">Status</th>
              {collection === "tournament" && (
                <>
                  <th className="p-3">Score</th>
                  <th className="p-3">Sharpe</th>
                  <th className="p-3">Win Rate</th>
                  <th className="p-3">Drawdown</th>
                  <th className="p-3">Qualified</th>
                </>
              )}
              {collection === "agents" && (
                <>
                  <th className="p-3">Namespace</th>
                  <th className="p-3">Candidate Digest</th>
                  <th className="p-3">Pair</th>
                </>
              )}
              <th className="p-3">Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {items.length === 0 && !loading ? (
              <tr>
                <td colSpan={7} className="p-6 text-center text-gray-400">
                  No records available in {collection}
                </td>
              </tr>
            ) : (
              items.map((item) => (
                <tr key={item.id} className="hover:bg-gray-50">
                  <td className="p-3 font-mono text-xs">{item.id}</td>
                  <td className="p-3">
                    <span
                      className={`inline-block px-2 py-0.5 text-xs rounded ${
                        item.status === "ACTIVE" || item.is_qualified
                          ? "bg-green-100 text-green-800"
                          : "bg-gray-100 text-gray-600"
                      }`}
                    >
                      {item.status || "UNKNOWN"}
                    </span>
                  </td>
                  {collection === "tournament" && (
                    <>
                      <td className="p-3">{formatMetric(item.score)}</td>
                      <td className="p-3">{formatMetric(item.sharpe_ratio)}</td>
                      <td className="p-3">{formatMetric(item.win_rate)}</td>
                      <td className="p-3">{formatMetric(item.max_drawdown)}</td>
                      <td className="p-3">{item.is_qualified ? "Yes" : "No"}</td>
                    </>
                  )}
                  {collection === "agents" && (
                    <>
                      <td className="p-3 font-mono text-xs">{item.namespace || "N/A"}</td>
                      <td className="p-3 font-mono text-xs truncate max-w-xs">
                        {item.candidate_digest || "N/A"}
                      </td>
                      <td className="p-3">{item.candidate_id || "N/A"}</td>
                    </>
                  )}
                  <td className="p-3">
                    {collection === "agents" && (
                      <button
                        className="text-blue-600 hover:underline text-xs"
                        onClick={() => setSelectedAgent(item)}
                      >
                        Inspect
                      </button>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination Controls */}
      <div className="flex items-center justify-between text-sm text-gray-600 mb-6">
        <div>
          Showing {items.length} records in <strong>{collection}</strong>
        </div>
        <div className="flex gap-2">
          <button
            disabled={cursorHistory.length === 0}
            onClick={handlePrev}
            className="px-3 py-1 border rounded disabled:opacity-40 disabled:cursor-not-allowed hover:bg-gray-50"
          >
            Previous
          </button>
          <button
            disabled={!nextCursor}
            onClick={handleNext}
            className="px-3 py-1 border rounded disabled:opacity-40 disabled:cursor-not-allowed hover:bg-gray-50"
          >
            Next
          </button>
        </div>
      </div>

      {/* Agent Detail Modal / Inspector */}
      {selectedAgent && (
        <div className="border rounded-md p-4 bg-gray-50">
          <h2 className="text-lg font-bold mb-2">Agent Details: {selectedAgent.id}</h2>
          <div className="grid grid-cols-2 gap-4 text-xs font-mono">
            <div>
              <span className="text-gray-500">Namespace:</span> {selectedAgent.namespace}
            </div>
            <div>
              <span className="text-gray-500">Status:</span> {selectedAgent.status}
            </div>
            <div>
              <span className="text-gray-500">Candidate Digest:</span>{" "}
              {selectedAgent.candidate_digest}
            </div>
            <div>
              <span className="text-gray-500">Strategy ID:</span> {selectedAgent.strategy_id}
            </div>
          </div>
          <button
            onClick={() => setSelectedAgent(null)}
            className="mt-3 text-xs bg-gray-200 px-2 py-1 rounded"
          >
            Close
          </button>
        </div>
      )}
    </div>
  );
};

export default ResearchDashboard;
