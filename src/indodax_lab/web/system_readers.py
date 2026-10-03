"""Real read-only owners for the System API: host, clock, market data, backups, logs.

Each reader returns a `SourceSnapshot` of plain text items. Nothing here changes the host;
anything that cannot be measured raises, and the System API then reports that source UNAVAILABLE
instead of showing a guess.
"""

from __future__ import annotations

import logging
import os
import platform
import socket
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
def host_reader(state_dir: Path | None = None) -> Callable[[], SourceSnapshot]:
    import psutil  # a declared dependency of the API image; absence makes the source UNAVAILABLE

    state = Path(state_dir) if state_dir else Path.cwd()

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
                f"Disk {state.anchor or '/'}",
                f"{disk.percent:.0f}%",
                f"{disk.used / 2**30:.0f} / {disk.total / 2**30:.0f} GB",
            ),
            _item(
                "uptime",
                "Host uptime",
                f"{days}d {rest // 3600:02d}h",
                f"since {boot.strftime('%Y-%m-%d %H:%M')} UTC",
            ),
            _item("host", "Host", socket.gethostname()),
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
                "Network I/O",
                f"{net.bytes_recv / 2**20:.0f} MB in · {net.bytes_sent / 2**20:.0f} MB out",
                "since boot",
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
def backup_reader(directory: Path) -> Callable[[], SourceSnapshot]:
    folder = Path(directory)

    def read() -> SourceSnapshot:
        # A backup is a loose file or a verified bundle directory (its manifest dates the bundle).
        files = [path for path in folder.iterdir() if path.is_file()]
        files += [manifest for manifest in folder.glob("*/transfer_manifest.json") if manifest.is_file()]
        if not files:
            raise FileNotFoundError("NO_BACKUP_FILES")
        newest = max(files, key=lambda path: path.stat().st_mtime)
        label = newest.parent.name if newest.name == "transfer_manifest.json" else newest.name
        age = max(0.0, time.time() - newest.stat().st_mtime)
        minutes = int(age // 60)
        items = [
            _item("last_backup", "Last backup", f"{minutes} min ago", label),
            _item("backup_size", "Last backup size", f"{newest.stat().st_size / 2**20:.1f} MB"),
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
    return readers, handler
