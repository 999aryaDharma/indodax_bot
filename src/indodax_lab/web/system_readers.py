"""Real read-only owners for the System API: host, clock, market data, backups, logs.

Each reader returns a `SourceSnapshot` of plain text items. Nothing here changes the host;
anything that cannot be measured raises, and the System API then reports that source UNAVAILABLE
instead of showing a guess.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import socket
import sqlite3
import struct
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from indodax_lab.web.system_api import SourceSnapshot

NTP_HOST = "pool.ntp.org"
NTP_EPOCH_DELTA = 2208988800  # seconds between 1900 and 1970


def _now() -> datetime:
    return datetime.now(UTC)


def _snapshot(source: str, items: Sequence[dict[str, str]]) -> SourceSnapshot:
    return SourceSnapshot(
        source=source, revision=str(int(time.time())), observed_at=_now(), items=items
    )


def _item(id_: str, label: str, text: str, detail: str | None = None) -> dict[str, str]:
    item = {"id": id_, "label": label, "text": text}
    if detail is not None:
        item["detail"] = detail
    return item


# -- host ------------------------------------------------------------------------------------
def host_reader(
    state_dir: Path | None = None, *, container: bool | None = None
) -> Callable[[], SourceSnapshot]:
    """Inside a container the hostname, network counters and mounts are the container's own:
    those items say "container view" instead of passing for host facts."""
    import psutil  # a declared dependency of the API image; absence makes the source UNAVAILABLE

    state = Path(state_dir) if state_dir else Path.cwd()
    in_container = Path("/.dockerenv").exists() if container is None else container
    view = "container view" if in_container else None

    def read() -> SourceSnapshot:
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(str(state))
        boot = datetime.fromtimestamp(psutil.boot_time(), UTC)
        uptime = _now() - boot
        days, rest = divmod(int(uptime.total_seconds()), 86400)
        net = psutil.net_io_counters()
        items = [
            _item(
                "cpu_load",
                "CPU load (1m)",
                f"{psutil.cpu_percent(interval=0.2):.1f}%",
                f"of {psutil.cpu_count(logical=True)} logical CPUs",
            ),
            _item(
                "memory",
                "Memory",
                f"{memory.percent:.0f}%",
                f"{memory.used / 2**30:.1f} / {memory.total / 2**30:.1f} GB",
            ),
            _item(
                "disk",
                f"Disk {state}",
                f"{disk.percent:.0f}%",
                f"{disk.used / 2**30:.0f} / {disk.total / 2**30:.0f} GB"
                + (f" · {view}: the volume mounted here" if view else ""),
            ),
            _item(
                "uptime",
                "Host uptime",
                f"{days}d {rest // 3600:02d}h",
                f"since {boot.strftime('%Y-%m-%d %H:%M')} UTC",
            ),
            _item("host", "Container", socket.gethostname(), f"{view}; host name not visible")
            if view
            else _item("host", "Host", socket.gethostname()),
            _item("os", "OS", f"{platform.system()} {platform.release()}"),
            _item("kernel", "Kernel", platform.version()[:120]),
            _item(
                "machine",
                "Machine",
                f"{platform.machine()} · {psutil.cpu_count(logical=False) or '?'} cores",
            ),
            _item("timezone", "Timezone", time.tzname[0]),
            _item("python", "Python", platform.python_version()),
            _item(
                "network",
                "Network I/O (container)" if view else "Network I/O",
                f"{net.bytes_recv / 2**20:.0f} MB in · {net.bytes_sent / 2**20:.0f} MB out",
                "since the container started" if view else "since boot",
            ),
        ]
        return _snapshot("local.host", items)

    return read


# -- clock -----------------------------------------------------------------------------------
def ntp_offset_seconds(host: str = NTP_HOST, timeout: float = 2.0) -> float:
    """Local clock minus NTP time, from one SNTP exchange (millisecond-level, one sample)."""
    packet = b"\x1b" + 47 * b"\0"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        t0 = time.time()
        sock.sendto(packet, (host, 123))
        data, _ = sock.recvfrom(512)
        t3 = time.time()
    if len(data) < 48:
        raise OSError("SHORT_NTP_REPLY")
    fields = struct.unpack("!12I", data[:48])
    server_rx = fields[8] - NTP_EPOCH_DELTA + fields[9] / 2**32
    server_tx = fields[10] - NTP_EPOCH_DELTA + fields[11] / 2**32
    return ((t0 - server_rx) + (t3 - server_tx)) / 2


def clock_reader(
    probe: Callable[[], float] = ntp_offset_seconds, ttl_seconds: float = 30.0
) -> Callable[[], SourceSnapshot]:
    cache: dict[str, tuple[float, float]] = {}

    def read() -> SourceSnapshot:
        now = time.monotonic()
        hit = cache.get("offset")
        if hit is None or now - hit[0] > ttl_seconds:
            hit = (now, probe())
            cache["offset"] = hit
        offset_ms = hit[1] * 1000
        magnitude = abs(offset_ms)
        state = "HEALTHY" if magnitude < 250 else "UNSAFE"
        items = [
            _item(
                "ntp_offset",
                "NTP offset",
                f"{offset_ms:+.0f} ms",
                f"{state} · limit 250 ms · one SNTP sample from {NTP_HOST}",
            ),
            _item(
                "clock_state", "Clock state", state, "UNSAFE blocks order submission in Production"
            ),
        ]
        return _snapshot("local.clock", items)

    return read


# -- backups ---------------------------------------------------------------------------------
def _bundle_bytes(manifest: Path) -> int:
    # The manifest's total spares walking every member (~40k wire files) on each request.
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    total = data.get("total_bytes") if isinstance(data, dict) else None
    if isinstance(total, int):
        return total
    return sum(p.stat().st_size for p in manifest.parent.rglob("*") if p.is_file())


def backup_reader(directory: Path) -> Callable[[], SourceSnapshot]:
    folder = Path(directory)
    sizes: dict[Path, int] = {}  # a published bundle never changes: size it once

    def read() -> SourceSnapshot:
        # A backup is a loose file or a verified bundle directory (its manifest dates the bundle).
        files = [path for path in folder.iterdir() if path.is_file()]
        files += [m for m in folder.glob("*/transfer_manifest.json") if m.is_file()]
        if not files:
            raise FileNotFoundError("NO_BACKUP_FILES")
        newest = max(files, key=lambda path: path.stat().st_mtime)
        bundle = newest.name == "transfer_manifest.json"
        label = newest.parent.name if bundle else newest.name
        if bundle:
            if newest not in sizes:
                sizes[newest] = _bundle_bytes(newest)
            size = sizes[newest]
        else:
            size = newest.stat().st_size
        age = max(0.0, time.time() - newest.stat().st_mtime)
        minutes = int(age // 60)
        items = [
            _item("last_backup", "Last backup", f"{minutes} min ago", label),
            _item("backup_size", "Last backup size", f"{size / 2**20:.1f} MB"),
            _item("backup_count", "Backups on disk", str(len(files))),
        ]
        return _snapshot("local.backup", items)

    return read


# -- market data -----------------------------------------------------------------------------
def public_market_reader(
    pairs: Sequence[str] = ("btc_idr", "eth_idr"),
    fetch: Callable[[str, float], object] | None = None,
) -> Callable[[], SourceSnapshot]:
    from indodax_lab.api.services.observation import TICKER_URL, _fetch_json

    get = fetch or _fetch_json

    def read() -> SourceSnapshot:
        started = time.perf_counter()
        payload = get(TICKER_URL, 5.0)
        latency_ms = (time.perf_counter() - started) * 1000
        tickers = payload["tickers"]  # type: ignore[index]
        items = []
        for pair in pairs:
            row = tickers[pair]
            event_age = max(0.0, time.time() - float(row["server_time"]))
            state = "HEALTHY" if event_age < 60 else "STALE"
            bid, ask = float(row["buy"]), float(row["sell"])
            spread = (ask - bid) / ask * 100 if ask else 0.0
            items.append(
                _item(
                    pair,
                    pair.upper().replace("_", "/"),
                    f"{state} · {event_age:.1f} s",
                    f"last {row['last']} · spread {spread:.2f}% · ticker latency {latency_ms:.0f} ms",
                )
            )
        return _snapshot("production.market-data", items)

    return read


# -- shadow fleet ----------------------------------------------------------------------------
def _feed_pair(manifest_json: str) -> str | None:
    """`indodax:public:BTC/IDR:1h` -> `btc_idr` (None when the manifest names no such feed)."""
    try:
        identity = json.loads(manifest_json)["canonical_feed_identity"]
        base, quote = identity.split(":")[2].split("/")
    except (ValueError, KeyError, IndexError, TypeError):
        return None
    return f"{base}_{quote}".lower()


def shadow_health_reader(
    agents_dir: Path,
    *,
    interval_seconds: int | None = None,
    clock: Callable[[], datetime] = _now,
) -> Callable[[], SourceSnapshot]:
    """Shadow agents' lifecycle and incidents, and the feed's last bar per pair (read-only).

    WARN when a pair with a RUNNING agent has had no new closed bar for more than two feed
    intervals (the interval the feed saved; else `interval_seconds`), has no bar at all, or the
    interval is unknown, and when any agent is HALTED. A pair whose agents all stopped is IDLE.
    A missing registry or feed state raises, so the source reads UNAVAILABLE, never zero.
    """
    from indodax_lab.paper.live_feed import INTERVAL_SECONDS

    root = Path(agents_dir)

    def read() -> SourceSnapshot:
        registry, feed = root / "agents.sqlite", root / "feed_state.json"
        for path in (registry, feed):
            if not path.is_file():
                raise FileNotFoundError(f"SHADOW_HEALTH_SOURCE_MISSING:{path.name}")
        db = sqlite3.connect(f"file:{registry.as_posix()}?mode=ro", uri=True)
        try:
            agents = db.execute(
                "SELECT agent_id, version, lifecycle, coverage_gap, incidents_json, manifest_json "
                "FROM agents ORDER BY agent_id, version"
            ).fetchall()
        finally:
            db.close()
        state = json.loads(feed.read_text(encoding="utf-8"))
        cursors = state["cursors"]
        step = INTERVAL_SECONDS.get(state.get("interval") or "", interval_seconds)
        running = {_feed_pair(a[5]) for a in agents if a[2] == "RUNNING"} - {None}
        now = clock()
        warnings, items = [], []
        if running and step is None:
            warnings.append("feed interval unknown: bar age cannot be judged")
        for pair in sorted(set(cursors) | running):
            at = cursors.get(pair)
            if at is None:
                warnings.append(f"{pair} has RUNNING agents but no bar yet")
                items.append(_item(f"feed:{pair}", f"Feed {pair}", "NO_BAR",
                                   "RUNNING agents, the feed has published no bar for this pair"))
                continue
            minutes = int((now - datetime.fromisoformat(at)).total_seconds() // 60)
            if pair not in running:
                label = "IDLE"  # no RUNNING agent: the feed rightly skips this pair
            elif step is None:
                label = "UNKNOWN"
            elif minutes * 60 > 2 * step:
                label = "STALE"
                warnings.append(f"{pair} no new bar for {minutes} min")
            else:
                label = "HEALTHY"
            limit = f"WARN past {2 * step // 60} min" if step else "interval unknown"
            items.append(_item(f"feed:{pair}", f"Feed {pair}",
                               f"{label} · last bar {minutes} min ago",
                               f"last closed bar {at} · {limit}"))
        for agent_id, version, lifecycle, gap, incidents_json, _ in agents:
            incidents = json.loads(incidents_json or "[]")
            if lifecycle == "HALTED":
                warnings.append(f"{agent_id} HALTED")
            detail = f"incidents: {len(incidents)}"
            if incidents:
                detail += f" · last: {incidents[-1]}"
            if gap:  # history: the latest gap stays until a newer one, it is not a live alarm
                detail += f" · last coverage gap (historical): {gap}"
            items.append(_item(f"agent:{agent_id}:{version}", f"{agent_id} {version}", lifecycle,
                               detail))
        summary = _item(
            "shadow_health", "Shadow fleet", "WARN" if warnings else "HEALTHY",
            "; ".join(warnings) or f"{len(agents)} agents · {len(cursors)} pairs",
        )
        return _snapshot("research.shadow-health", [summary, *items])

    return read


# -- logs ------------------------------------------------------------------------------------
class RingLogHandler(logging.Handler):
    """Keeps the most recent log records in memory so the console can show them."""

    def __init__(self, capacity: int = 1000) -> None:
        super().__init__()
        self.records: deque[logging.LogRecord] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def logs_reader(handler: RingLogHandler) -> Callable[[], SourceSnapshot]:
    def read() -> SourceSnapshot:
        items = []
        for index, record in enumerate(reversed(list(handler.records))):
            stamp = datetime.fromtimestamp(record.created, UTC).strftime("%Y-%m-%d %H:%M:%S")
            message = record.getMessage()
            items.append(
                _item(
                    f"log-{int(record.created * 1000)}-{index}",
                    f"{stamp} {record.levelname} {record.name}",
                    message[:240],
                    message if len(message) > 240 else None,
                )
            )
        return _snapshot("local.logs", items[:1000])

    return read


# -- notifications ---------------------------------------------------------------------------
def notifications_reader(environ: Mapping[str, str] | None = None) -> Callable[[], SourceSnapshot]:
    """The approvals Telegram channel as this process's environment declares it.

    Reports only whether the dedicated bot token is set and how many chats are authorized, never
    the token or a chat id, and never probes Telegram: it is configuration, not delivery health.
    """
    env = os.environ if environ is None else environ

    def read() -> SourceSnapshot:
        token = bool(env.get("INDODAX_APPROVAL_BOT_TOKEN", "").strip())
        chats = [c for c in env.get("INDODAX_APPROVAL_CHAT_IDS", "").split(",") if c.strip()]
        if token and chats:
            state = "CONFIGURED"
        elif token:
            state = "INCOMPLETE"  # a bot with an empty allow-list authorizes nobody
        else:
            state = "NOT_CONFIGURED"
        detail = (
            f"bot token set: {'yes' if token else 'no'} · authorized chats: {len(chats)} · "
            "read from this process's environment; delivery is not probed"
        )
        from indodax_lab.control.incident_escalation import policy_from_env

        policy = policy_from_env(env)
        if state != "CONFIGURED":
            escalation, why = "NOT_CONFIGURED", "needs the approvals Telegram bot above"
        elif policy is None:
            escalation, why = "DISABLED", "INDODAX_INCIDENT_ESCALATION=off"
        else:
            escalation, why = "ENABLED", policy.describe()
        return _snapshot(
            "local.notifications",
            [
                _item("approvals_telegram", "Telegram approvals", state, detail),
                _item(
                    "incident_escalation",
                    "Incident escalation (Telegram)",
                    escalation,
                    f"{why} · acknowledged with a button in the chat · live stack only: the demo stack never escalates",
                ),
            ],
        )

    return read


# -- settings --------------------------------------------------------------------------------
def settings_reader(api_version: str = "1.0.0") -> Callable[[], SourceSnapshot]:
    def read() -> SourceSnapshot:
        items = [
            _item("log_level", "Log level", logging.getLevelName(logging.getLogger().level)),
            _item(
                "timezone", "Display timezone", "Asia/Makassar (UTC+8)", "API timestamps stay UTC"
            ),
            _item("environment", "Environment", os.environ.get("APP_ENVIRONMENT", "local")),
            _item("api_version", "API version", api_version),
        ]
        return _snapshot("local.settings", items)

    return read


# -- service health ----------------------------------------------------------------------------
def services_reader(
    probes: Sequence[tuple[str, str, str]],
    fetch: Callable[[str, float], object] | None = None,
) -> Callable[[], SourceSnapshot]:
    """Self plus configured HTTP health probes: (name, role, url). One short GET per probe."""
    import urllib.request

    def default_fetch(url: str, timeout: float) -> object:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - owner-configured
            return response.status

    get = fetch or default_fetch
    started = time.monotonic()

    def read() -> SourceSnapshot:
        items = [
            _item(
                "system-api",
                "system-api",
                "UP",
                f"this process · pid {os.getpid()} · up {int(time.monotonic() - started)} s",
            )
        ]
        for name, role, url in probes:
            t0 = time.perf_counter()
            try:
                get(url, 1.0)
                state, detail = "UP", f"{role} · {(time.perf_counter() - t0) * 1000:.0f} ms"
            except Exception as exc:  # a failed probe is a fact about the service, not an error
                state, detail = "DOWN", f"{role} · {type(exc).__name__}"
            items.append(_item(name, name, state, detail))
        return _snapshot("local.infrastructure", items)

    return read


def parse_probes(text: str) -> list[tuple[str, str, str]]:
    """`name|role|url;name|role|url` (the owner's SYSTEM_SERVICE_PROBES setting)."""
    probes = []
    for chunk in filter(None, (part.strip() for part in text.split(";"))):
        name, role, url = (field.strip() for field in chunk.split("|", 2))
        if not url.startswith(("http://127.0.0.1", "http://localhost")):
            raise ValueError("SERVICE_PROBE_MUST_BE_LOOPBACK")
        probes.append((name, role, url))
    return probes


def build_system_readers(
    environ: dict[str, str] | None = None,
) -> tuple[dict[str, Callable[[], SourceSnapshot]], RingLogHandler]:
    """Readers for everything this host can honestly measure; the rest stay UNAVAILABLE."""
    env = os.environ if environ is None else environ
    handler = RingLogHandler()
    logging.getLogger().addHandler(handler)
    readers: dict[str, Callable[[], SourceSnapshot]] = {
        "local.clock": clock_reader(),
        "production.market-data": public_market_reader(),
        "local.logs": logs_reader(handler),
        "local.settings": settings_reader(),
        "local.notifications": notifications_reader(env),
        "local.infrastructure": services_reader(parse_probes(env.get("SYSTEM_SERVICE_PROBES", ""))),
    }
    try:
        readers["local.host"] = host_reader(
            Path(env["SYSTEM_STATE_DIR"]) if env.get("SYSTEM_STATE_DIR") else None
        )
    except ImportError:
        pass  # psutil missing: host stays UNAVAILABLE
    if env.get("BACKUP_DIR"):
        readers["local.backup"] = backup_reader(Path(env["BACKUP_DIR"]))
    if env.get("SHADOW_AGENTS_DIR"):
        readers["research.shadow-health"] = shadow_health_reader(Path(env["SHADOW_AGENTS_DIR"]))
    return readers, handler
