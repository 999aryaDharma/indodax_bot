"""Copy the ASUS backup bundles to this machine (the off-host copy), verified on arrival.

    python scripts/pull_offhost_backups.py --dest D:/indodax-offhost [--host asus-server]

Read-only on ASUS. The bundles belong to uid 10001, so a throwaway container of the trader image
(no network) streams each new one over ssh. Each bundle is checked here against its own
transfer manifest, then renamed into place. Bundles already copied are never pulled again, and
nothing is deleted on either side. Run it whenever the laptop is on; a daily task is enough.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from indodax_lab.operations.staging import verify_bundle  # noqa: E402

SOURCES = {
    "production": "/var/backups/indodax/production",
    "research": "/srv/storage/trading-bot/backups/research",
}
IMAGE = "indodax-trading-trader"


def remote(host: str, directory: str, *command: str) -> list[str]:
    """`command` in a throwaway container that sees only `directory`, read-only.

    `--mount` fails on a missing directory, unlike `-v`, which would create it as root.
    """
    return [
        "ssh", host, "docker", "run", "--rm", "--network", "none", "--user", "10001:10001",
        "--mount", f"type=bind,src={directory},dst=/b,readonly",
        "--entrypoint", command[0], IMAGE, *command[1:],
    ]


def pull(host: str, dest: Path, command=remote) -> dict[str, list[str]]:  # noqa: ANN001
    report: dict[str, list[str]] = {"pulled": [], "missing_sources": []}
    for name, directory in SOURCES.items():
        listing = subprocess.run(command(host, directory, "ls", "/b"), capture_output=True,
                                 text=True)
        if listing.returncode != 0:  # e.g. the backup timer is not installed yet
            report["missing_sources"].append(name)
            continue
        for bundle in listing.stdout.split():
            target = dest / name / bundle
            if target.exists():
                continue
            partial = dest / name / f".partial-{bundle}"
            shutil.rmtree(partial, ignore_errors=True)
            partial.mkdir(parents=True)
            stream = command(host, directory, "tar", "-C", "/b", "-cf", "-", bundle)
            with subprocess.Popen(stream, stdout=subprocess.PIPE) as proc:
                with tarfile.open(fileobj=proc.stdout, mode="r|") as archive:
                    archive.extractall(partial, filter="data")
            if proc.returncode != 0:
                raise RuntimeError(f"PULL_FAILED:{name}/{bundle}")
            verify_bundle(partial / bundle)  # a corrupt copy stays .partial, never in place
            (partial / bundle).rename(target)
            partial.rmdir()
            report["pulled"].append(f"{name}/{bundle}")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dest", type=Path, required=True)
    parser.add_argument("--host", default="asus-server")
    args = parser.parse_args(argv)
    print(json.dumps(pull(args.host, args.dest), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
