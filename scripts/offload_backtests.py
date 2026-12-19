"""Run Workbench backtests on the laptop and add the finished ones to the ASUS Research root.

ASUS replays about three times slower and gives the Research console one CPU, so heavy work runs on
Lenovo. Full procedure: docs/runbooks/OFFLOAD-TO-LAPTOP.md.

    python scripts/offload_backtests.py run   --root COPY pipe_sol_c02_m06 ...        # laptop
    python scripts/offload_backtests.py pack  --root COPY --out BUNDLE EXPERIMENT ... # laptop
    python scripts/offload_backtests.py merge --root /research --bundle BUNDLE        # ASUS

`merge` only ever adds: every file hash is verified first, and an experiment, job or plan that is
already there with other content refuses the whole bundle before anything is written. Stop the
Research console while it runs (one writer per store); the shadow feed stays up.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

CATALOG = "experiments/experiments.sqlite"
QUEUE = "exp_queue.sqlite"


def _run_one(root: str, pipeline_id: str) -> tuple[str, str, float]:
    from fastapi.testclient import TestClient

    from scripts import mvp_flow as flow
    from scripts.dev_research_server import create_local_research_app

    began = time.monotonic()
    _, short, *rest = pipeline_id.split("_")
    pair = f"{short}_idr"
    app = create_local_research_app(
        Path(root), enable_experiments=True, enable_lifecycle=True,
        recover_experiments=False,  # a run still RUNNING on ASUS when copied belongs to ASUS
    )
    with TestClient(app) as client:
        dataset = flow._dataset_for(client, pair)
        ref = flow._pipeline_ref(client, pipeline_id)
        body = {"pipeline_ref": ref, "dataset_ref": dataset["artifact_ref"], "seed": flow.SEED}
        flow._ok(client.post("/research/pipelines/plans", json=body), f"plan {pipeline_id}")
        name = "-".join(["mvp", pair, *rest])
        done = flow._experiment(client, name, dataset, ref, pair)
    return pipeline_id, done["experiment_id"], round((time.monotonic() - began) / 60, 1)


def run(root: Path, pipelines: list[str], workers: int) -> None:
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for future in [pool.submit(_run_one, str(root), p) for p in pipelines]:
            print(*future.result(), "min", flush=True)


def _rows(path: Path, table: str, key: str, value: str) -> dict | None:
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        row = db.execute(f"SELECT * FROM {table} WHERE {key} = ?", (value,)).fetchone()  # noqa: S608
        return dict(row) if row else None


def _finished(root: Path, experiment_id: str) -> dict:
    """The catalog row, its queue rows and where its verified result lives."""
    row = _rows(root / CATALOG, "experiments", "experiment_id", experiment_id)
    if row is None or row["status"] != "SUCCESS":
        raise SystemExit(f"NOT_A_FINISHED_EXPERIMENT:{experiment_id}")
    result = json.loads(row["result_json"])
    digest = result["artifact_sha256"]
    name = PureWindowsPath(result["artifact_path"]).name  # parses both separators
    relative = f"experiments/{experiment_id}/results/{name}"
    job = _rows(root / QUEUE, "jobs", "job_id", row["job_id"])
    stored = _rows(root / QUEUE, "job_artifacts", "job_id", row["job_id"])
    artifact = f"{QUEUE}.artifacts/{digest[:2]}/{digest}"
    if not job or not stored or job["status"] != "SUCCESS" or job["result_artifact_hash"] != digest:
        raise SystemExit(f"JOB_DOES_NOT_MATCH_RESULT:{experiment_id}")
    for member in (relative, artifact):
        if hashlib.sha256((root / member).read_bytes()).hexdigest() != digest:
            raise SystemExit(f"RESULT_CHECKSUM_MISMATCH:{experiment_id}:{member}")
    plan = f"runtime_plans/{json.loads(row['manifest_json'])['pipeline_ref']['id']}.json"
    return {
        "row": row, "job": job, "stored": stored, "result": result,
        "relative": relative, "artifact": artifact, "plan": plan,
    }


def pack(root: Path, out: Path, experiment_ids: list[str]) -> None:
    from indodax_lab.operations.backup import create_backup_bundle

    members = [CATALOG, QUEUE]
    for experiment_id in experiment_ids:
        found = _finished(root, experiment_id)
        members += [f"experiments/{experiment_id}", found["artifact"], found["plan"]]
    create_backup_bundle(root, list(dict.fromkeys(members)), out, source_host="lenovo")
    print(f"packed {len(experiment_ids)} experiment(s) -> {out}")


def _insert(db: sqlite3.Connection, table: str, row: dict) -> None:
    marks = ", ".join("?" for _ in row)
    db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({marks})", tuple(row.values()))  # noqa: S608


def merge(root: Path, bundle: Path) -> None:
    from indodax_lab.operations.model_packages import _assert_research_root
    from indodax_lab.operations.staging import verify_bundle

    root = _assert_research_root(root)
    files = [Path(name).parts for name in verify_bundle(bundle).files]
    incoming = {}
    for experiment_id in sorted({p[1] for p in files if p[0] == "experiments" and len(p) > 2}):
        found = _finished(bundle, experiment_id)
        here = _rows(root / CATALOG, "experiments", "experiment_id", experiment_id)
        if here is not None:
            if not here["result_json"] or any(
                json.loads(here["result_json"])[key] != found["result"][key]
                for key in ("result_digest", "artifact_sha256")
            ):
                raise SystemExit(f"EXPERIMENT_CONFLICT:{experiment_id}")
            print(experiment_id, "already there")
            continue
        job = _rows(root / QUEUE, "jobs", "job_id", found["row"]["job_id"])
        if job is not None and job["result_artifact_hash"] != found["job"]["result_artifact_hash"]:
            raise SystemExit(f"JOB_CONFLICT:{experiment_id}")
        plan = root / found["plan"]
        if plan.exists() and plan.read_bytes() != (bundle / found["plan"]).read_bytes():
            raise SystemExit(f"PLAN_CONFLICT:{found['plan']}")
        if (root / "experiments" / experiment_id).exists():
            raise SystemExit(f"EXPERIMENT_DIRECTORY_EXISTS:{experiment_id}")
        incoming[experiment_id] = (found, job is None)

    for experiment_id, (found, new_job) in incoming.items():
        for member in (found["artifact"], found["plan"]):
            (root / member).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(bundle / member, root / member)
        target = root / "experiments" / experiment_id
        staging = target.with_name(f".incoming-{experiment_id}")
        shutil.rmtree(staging, ignore_errors=True)  # left by an interrupted merge
        shutil.copytree(bundle / "experiments" / experiment_id, staging)
        path = str(root / found["artifact"])
        if new_job:
            with closing(sqlite3.connect(root / QUEUE)) as db, db:
                _insert(db, "jobs", found["job"] | {"result_artifact_path": path})
                _insert(db, "job_artifacts", found["stored"] | {"artifact_path": path})
        os.replace(staging, target)
        # Packaging a candidate reads this path as it is stored, so it must name this host's file.
        result = found["result"] | {"artifact_path": str(root / found["relative"])}
        with closing(sqlite3.connect(root / CATALOG)) as db, db:  # last: now the console lists it
            _insert(db, "experiments", found["row"] | {"result_json": json.dumps(result)})
        print(experiment_id, "added")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "pack", "merge"):
        command = sub.add_parser(name)
        command.add_argument("--root", type=Path, required=True)
        if name == "run":
            command.add_argument("--workers", type=int, default=4)
            command.add_argument("pipelines", nargs="+")
        elif name == "pack":
            command.add_argument("--out", type=Path, required=True)
            command.add_argument("experiments", nargs="+")
        else:
            command.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "run":
        run(args.root, args.pipelines, args.workers)
    elif args.command == "pack":
        pack(args.root, args.out, args.experiments)
    else:
        merge(args.root, args.bundle)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
