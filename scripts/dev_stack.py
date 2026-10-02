"""One command for the isolated local application (Production preview, Research, System, UI).

    python scripts/dev_stack.py                      # read-only Production preview
    python scripts/dev_stack.py --production demo    # fake Production sources, every workflow
    python scripts/dev_stack.py --production live    # REAL read-only account, local sandbox
    python scripts/dev_stack.py --no-seed            # do not seed a fresh Research state root

It replaces four hand-started terminals so the frontend proxy always points at the ports that
were actually started. It never stops processes it did not start and refuses busy ports.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
DEFAULT_PORTS = {"production": 8120, "research": 8121, "system": 8122, "ui": 5177}
HEALTH_TIMEOUT_SECONDS = 90.0
CREDENTIAL_NAMES = (
    "INDODAX_VIEW_API_KEY",
    "INDODAX_VIEW_SECRET_KEY",
    "INDODAX_API_KEY",
    "INDODAX_SECRET_KEY",
)
CREDENTIAL_PAIRS = (
    ("INDODAX_VIEW_API_KEY", "INDODAX_VIEW_SECRET_KEY"),
    ("INDODAX_API_KEY", "INDODAX_SECRET_KEY"),
)


class PortsBusyError(RuntimeError):
    def __init__(self, busy: dict[str, int]) -> None:
        self.busy = busy
        listing = ", ".join(f"{name}:{port}" for name, port in busy.items())
        super().__init__(
            f"Ports already in use ({listing}). Stop the owner yourself or choose other ports; "
            "this launcher never stops processes it did not start."
        )


@dataclass(frozen=True)
class Service:
    name: str
    port: int
    command: list[str]
    health_path: str
    env: dict[str, str] = field(default_factory=dict, repr=False)
    cwd: Path = ROOT


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--production", choices=("preview", "demo", "live"), default="preview")
    parser.add_argument("--production-port", type=int, default=DEFAULT_PORTS["production"])
    parser.add_argument("--research-port", type=int, default=DEFAULT_PORTS["research"])
    parser.add_argument("--system-port", type=int, default=DEFAULT_PORTS["system"])
    parser.add_argument("--ui-port", type=int, default=DEFAULT_PORTS["ui"])
    parser.add_argument(
        "--state-root",
        type=Path,
        default=ROOT / ".local-app" / "research",
        help="Research state directory (kept separate from every Production database).",
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=ROOT / ".env",
        help="Read Indodax credentials from here for --production live (names only are used).",
    )
    parser.add_argument("--no-seed", action="store_true", help="Never seed sample research data.")
    parser.add_argument(
        "--synthetic-seed",
        action="store_true",
        help="Seed the old synthetic demo lifecycle instead of the real first-launch content.",
    )
    parser.add_argument("--python", default=sys.executable, help="Interpreter for the backends.")
    return parser


def backup_dir_for(state_root: Path) -> Path:
    """Bundles may not live inside the source root, so they sit beside it."""
    return state_root.parent / f"{state_root.name}-backups"


def ensure_local_backup(state_root: Path) -> None:
    """Take one real verified backup of the local databases so the host panel reads a real one."""
    backups = backup_dir_for(state_root)
    if any(backups.glob("*/transfer_manifest.json")):
        return
    databases = [path.name for path in state_root.glob("*.sqlite") if path.is_file()]
    if not databases:
        return
    from datetime import UTC, datetime

    sys.path.insert(0, str(ROOT / "src"))
    from indodax_lab.operations.backup import create_backup_bundle

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    create_backup_bundle(state_root, databases, backups / stamp, source_host="local")


def needs_seed(state_root: Path) -> bool:
    return not (Path(state_root) / "strategies.sqlite").exists()


def ensure_ports_valid(ports: dict[str, int]) -> None:
    for name, port in ports.items():
        if not 1 <= port <= 65535:
            raise SystemExit(f"Invalid {name} port: {port}")
    if len(set(ports.values())) != len(ports):
        raise SystemExit(f"Ports must be distinct: {ports}")


def port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def ensure_ports_free(ports: dict[str, int]) -> None:
    busy = {name: port for name, port in ports.items() if not port_is_free(port)}
    if busy:
        raise PortsBusyError(busy)


def load_indodax_credentials(
    env_file: Path, environ: dict[str, str] | os._Environ
) -> dict[str, str]:
    """Collect only the four Indodax credential variables; the process environment wins."""
    found: dict[str, str] = {}
    path = Path(env_file)
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export ") :].lstrip()
            name, separator, value = line.partition("=")
            name, value = name.strip(), value.strip()
            if separator and name in CREDENTIAL_NAMES and value:
                found[name] = value.strip("\"'")
    for name in CREDENTIAL_NAMES:
        if environ.get(name):
            found[name] = environ[name].strip()
    return found


def _complete_pair(credentials: dict[str, str]) -> bool:
    return any(all(name in credentials for name in pair) for pair in CREDENTIAL_PAIRS)


def build_plan(args: argparse.Namespace, environ: dict[str, str] | None = None) -> list[Service]:
    environ = os.environ if environ is None else environ
    ports = {
        "production": args.production_port,
        "research": args.research_port,
        "system": args.system_port,
        "ui": args.ui_port,
    }
    python = args.python
    production = [python, str(SCRIPTS / "dev_server.py"), "--port", str(ports["production"])]
    production_env: dict[str, str] = {}
    if args.production == "demo":
        production.append("--demo")
    elif args.production == "live":
        credentials = load_indodax_credentials(args.env_file, environ)
        if not _complete_pair(credentials):
            raise SystemExit(
                "--production live needs a complete Indodax key pair in "
                f"{args.env_file} or the environment (INDODAX_VIEW_API_KEY + "
                "INDODAX_VIEW_SECRET_KEY recommended, or INDODAX_API_KEY + INDODAX_SECRET_KEY). "
                "No value was read out or logged."
            )
        production.append("--live")
        production_env = credentials
    research = [
        python,
        str(SCRIPTS / "dev_research_server.py"),
        "--port",
        str(ports["research"]),
        "--state-root",
        str(args.state_root),
    ]
    if not args.no_seed and needs_seed(args.state_root):
        research.append("--seed")
    system = [python, str(SCRIPTS / "dev_system_server.py"), "--port", str(ports["system"])]
    npm = shutil.which("npm") or "npm"
    ui = [
        npm,
        "run",
        "dev",
        "--",
        "--host",
        "127.0.0.1",
        "--port",
        str(ports["ui"]),
        "--strictPort",
    ]
    return [
        Service(
            "production",
            ports["production"],
            production,
            "/api/v1/production/overview",
            env=production_env,
        ),
        Service("research", ports["research"], research, "/research/datasets"),
        Service(
            "system",
            ports["system"],
            system,
            "/api/v1/system/infrastructure",
            env={
                "BACKUP_DIR": str(backup_dir_for(Path(args.state_root))),
                "SYSTEM_SERVICE_PROBES": ";".join(
                    [
                        f"production-api|Production API (local)|http://127.0.0.1:{ports['production']}/api/v1/production/overview",
                        f"research-api|Research API (local)|http://127.0.0.1:{ports['research']}/research/datasets",
                        f"console-ui|Console (Vite)|http://127.0.0.1:{ports['ui']}/",
                    ]
                )
            },
        ),
        Service(
            "ui",
            ports["ui"],
            ui,
            "/",
            env={
                "BACKEND_PORT": str(ports["production"]),
                "RESEARCH_API_PORT": str(ports["research"]),
                "SYSTEM_API_PORT": str(ports["system"]),
            },
            cwd=ROOT / "frontend",
        ),
    ]


def _healthy(service: Service) -> bool:
    url = f"http://127.0.0.1:{service.port}{service.health_path}"
    try:
        with urllib.request.urlopen(url, timeout=3) as response:  # noqa: S310 - loopback only
            return 200 <= response.status < 300
    except (urllib.error.URLError, OSError):
        return False


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
    else:
        process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        process.kill()


def _tail(path: Path, lines: int = 12) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:])
    except OSError:
        return "(no log)"


def ensure_first_launch(state_root: Path) -> None:
    """Register what exists on this machine (real datasets, strategies, pipelines, first models).

    Idempotent: a second launch finds everything registered and does nothing. A failure is
    reported and never blocks the stack; the pages then show what is genuinely missing.
    """
    sys.path.insert(0, str(ROOT))
    try:
        from scripts.bootstrap_first_launch import bootstrap

        report = bootstrap(state_root)
        print(
            f"  first launch: {len(report['strategies'])} strategies, "
            f"{len(report['datasets'])} dataset windows, {len(report['pipelines'])} new pipelines"
        )
        for line in report["skipped"]:
            print(f"  note    dataset skipped: {line}")
        from indodax_lab.models.registry import ModelRegistry

        if not any(entry.registered for entry in ModelRegistry(state_root / "models").list_models()):
            from scripts.train_first_models import main as train

            train(["--state-root", str(state_root)])
        else:
            from scripts.train_first_models import ensure_extra_models

            ensure_extra_models(state_root)
        from scripts.bootstrap_first_launch import register_gated_pipelines

        gated = register_gated_pipelines(state_root)
        if gated:
            print(f"  first launch: {len(gated)} gated pipelines ({', '.join(gated)})")
    except Exception as exc:  # noqa: BLE001 - never block the stack on bootstrap
        print(f"  note    first-launch bootstrap incomplete: {type(exc).__name__}: {exc}")


def run(args: argparse.Namespace) -> int:
    if not args.no_seed and not args.synthetic_seed:
        ensure_first_launch(Path(args.state_root))
    services = build_plan(args)
    ports = {service.name: service.port for service in services}
    ensure_ports_valid(ports)
    try:
        ensure_ports_free(ports)
    except PortsBusyError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2

    log_dir = Path(tempfile.gettempdir()) / "indodax-local-app" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    started: list[tuple[Service, subprocess.Popen, Path]] = []
    print(f"Logs: {log_dir}")
    if args.production == "demo":
        print("*** Production is in DEMO mode: balances, orders and fills are FAKE. ***")
    elif args.production == "live":
        names = sorted(name for name in services[0].env)
        print(f"*** Production is LIVE-READ-ONLY: your REAL account is read (keys: {names}). ***")
        print("*** Commands are a LOCAL SANDBOX and never reach the exchange or live trading. ***")
        if "INDODAX_VIEW_API_KEY" not in services[0].env:
            print(
                "Note: no view-only key found; the local client only reads, but prefer a view key."
            )
    try:
        for service in services:
            log_path = log_dir / f"{service.name}.log"
            log_file = log_path.open("w", encoding="utf-8")
            process = subprocess.Popen(  # noqa: S603 - fixed argv built above
                service.command,
                cwd=service.cwd,
                env={**os.environ, **service.env, "PYTHONUNBUFFERED": "1"},
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
            started.append((service, process, log_path))
            print(f"  started {service.name:<10} pid={process.pid} port={service.port}")

        deadline = time.monotonic() + HEALTH_TIMEOUT_SECONDS
        pending = {service.name for service, _, _ in started}
        while pending and time.monotonic() < deadline:
            for service, process, log_path in started:
                if service.name not in pending:
                    continue
                if process.poll() is not None:
                    print(
                        f"\nERROR: {service.name} exited with {process.returncode}:",
                        file=sys.stderr,
                    )
                    print(_tail(log_path), file=sys.stderr)
                    return 1
                if _healthy(service):
                    pending.discard(service.name)
                    print(f"  ready   {service.name:<10} http://127.0.0.1:{service.port}")
            time.sleep(0.5)
        if pending:
            print(
                f"\nERROR: not ready within {HEALTH_TIMEOUT_SECONDS:.0f}s: {sorted(pending)}",
                file=sys.stderr,
            )
            for service, _, log_path in started:
                if service.name in pending:
                    print(f"--- {service.name} ---\n{_tail(log_path)}", file=sys.stderr)
            return 1

        try:
            ensure_local_backup(Path(args.state_root))
        except Exception as exc:  # the host panel then honestly reads UNAVAILABLE
            print(f"  note    local backup not taken: {type(exc).__name__}: {exc}")

        base = f"http://127.0.0.1:{ports['ui']}"
        print(
            f"\nOpen {base}/production/operations  ·  {base}/research/experiments  ·  "
            f"{base}/system/infrastructure\nPress Ctrl+C to stop only these processes."
        )
        while True:
            for service, process, log_path in started:
                if process.poll() is not None:
                    print(
                        f"\nERROR: {service.name} stopped ({process.returncode}):", file=sys.stderr
                    )
                    print(_tail(log_path), file=sys.stderr)
                    return 1
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nStopping local stack…")
        return 0
    finally:
        for _, process, _ in reversed(started):
            _stop(process)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(line_buffering=True)
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
