import { useEffect, useState } from "react";
import { Button } from "../../components/Button";
import { getResearchCollection, type ResearchCollection } from "../../api/research";

type Count = number | null;
type StepState = "DONE" | "START HERE" | "WAITING" | "UNKNOWN";

async function count(collection: ResearchCollection, signal: AbortSignal): Promise<Count> {
  try {
    const envelope = await getResearchCollection(collection, null, signal);
    if (envelope.status === "EMPTY") return 0;
    if (envelope.status === "AVAILABLE" || envelope.status === "PARTIAL") {
      return envelope.data ? envelope.data.total_count : null;
    }
    return null;
  } catch {
    return null;
  }
}

function open(path: string) {
  window.history.pushState({}, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

/** Empty-workspace guide. Each step is derived from what really exists, never assumed. */
export function FirstRunGuide() {
  const [counts, setCounts] = useState<{ datasets: Count; pipelines: Count } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([count("datasets", controller.signal), count("pipelines", controller.signal)]).then(
      ([datasets, pipelines]) => {
        if (!controller.signal.aborted) setCounts({ datasets, pipelines });
      },
    );
    return () => controller.abort();
  }, []);

  const datasets = counts?.datasets ?? null;
  const pipelines = counts?.pipelines ?? null;
  const loading = counts === null;
  const dataset: StepState = loading || datasets === null ? "UNKNOWN" : datasets > 0 ? "DONE" : "START HERE";
  const pipeline: StepState =
    loading || pipelines === null
      ? "UNKNOWN"
      : pipelines > 0
        ? "DONE"
        : dataset === "DONE"
          ? "START HERE"
          : "WAITING";
  const experiment: StepState = pipeline === "DONE" ? "START HERE" : "WAITING";

  const steps: { name: string; detail: string; state: StepState; action?: [string, string] }[] = [
    {
      name: "Dataset",
      detail: "Fetch, validate, and version market history",
      state: dataset,
      action: ["Open Dataset Lab", "/research/datasets"],
    },
    {
      name: "Pipeline",
      detail: "Compose typed strategy and model components",
      state: pipeline,
      action: ["Open Workbench", "/research/workbench"],
    },
    { name: "Experiment", detail: "Validate and run an immutable backtest", state: experiment },
  ];

  return (
    <section className="first-run" aria-label="First run">
      <h2>Research workspace is empty</h2>
      <p className="muted">
        Begin with a verified historical dataset. Every later result will retain its dataset, pipeline, policy, code, and artifact identities.
      </p>
      <ol className="first-run-steps">
        {steps.map((step) => (
          <li key={step.name} data-step={step.name} data-state={step.state}>
            <div>
              <strong>{step.name}</strong>
              <span className="muted">{step.detail}</span>
            </div>
            <span className={`badge-chip ${step.state === "START HERE" ? "badge-draft" : step.state === "DONE" ? "badge-active" : "badge-unset"}`}>
              {step.state}
            </span>
            {step.state === "START HERE" && step.action && (
              <Button variant="secondary" size="sm" onClick={() => open(step.action![1])}>
                {step.action[0]}
              </Button>
            )}
          </li>
        ))}
      </ol>
      <p className="muted">
        Research may create evidence and isolated shadow agents. No action here writes real venue orders.
      </p>
    </section>
  );
}
