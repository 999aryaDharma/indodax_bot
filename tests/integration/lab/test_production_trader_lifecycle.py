"""The live trader's start/stop hooks must fire under a real uvicorn server.

They start the feed, sync (stop watcher) and observation threads and release the trader lock. If
a FastAPI/Starlette upgrade silently stopped calling them, the trader would serve its API with no
feed and no exits, so this runs the actual server loop rather than TestClient.
"""

from __future__ import annotations

import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import uvicorn

from indodax_lab.api.app import create_app
from indodax_lab.runtimes.production.trader import attach_lifecycle


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_start_and_stop_fire_under_uvicorn(tmp_path: Path) -> None:
    app = create_app(
        production_namespace="production",
        production_state_root=tmp_path,
        venue_account_source=None,
    )
    events: list[str] = []
    attach_lifecycle(app, lambda: events.append("start"), lambda: events.append("stop"))
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 20
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline, "server did not start"
            time.sleep(0.05)
        assert events == ["start"]
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/production/overview", timeout=5)
        except urllib.error.HTTPError:
            pass  # any HTTP answer proves the app served after start
    finally:
        server.should_exit = True
        thread.join(timeout=20)
    assert not thread.is_alive()
    assert events == ["start", "stop"]
