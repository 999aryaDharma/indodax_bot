import os
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from indodax_lab.web.system_api import SourceSnapshot, create_system_app


def snapshot(source="local.logs", age=0, items=None):
    return SourceSnapshot(
        source,
        "fixture-1",
        datetime.now(UTC) - timedelta(seconds=age),
        items if items is not None else [{"id": "1", "label": "INFO", "text": "hello"}],
    )


def test_local_process_scope_and_external_unknowns():
    body = TestClient(create_system_app()).get("/api/v1/system/overview").json()
    assert body["data"]["process"]["pid"] == os.getpid()
    assert body["data"]["process"]["scope"] == "local-api-process"
    assert body["status"] == "PARTIAL"
    assert {x["evidence"]["source"] for x in body["data"]["sources"]} == {
        "local.host",
        "production.market-data",
        "research.market-data",
        "local.backup",
        "local.clock",
    }
    assert all(x["evidence"]["status"] == "UNAVAILABLE" for x in body["data"]["sources"])


def test_system_source_failure_freshness_and_namespace():
    def throwing():
        raise RuntimeError("password=hidden-secret")

    for reader, reason in [
        (throwing, "SOURCE_FAILED"),
        (lambda: snapshot(age=61), "SOURCE_STALE"),
        (lambda: snapshot("production.logs"), "SOURCE_NAMESPACE_MISMATCH"),
        (lambda: snapshot(age=-10), "SOURCE_INVALID"),
        (lambda: SourceSnapshot("local.logs", "r", datetime.now(), []), "SOURCE_INVALID"),
    ]:
        response = TestClient(create_system_app({"local.logs": reader})).get("/api/v1/system/logs")
        body = response.json()
        assert body["status"] == "UNAVAILABLE"
        assert body["data"]["sources"][0]["evidence"]["reason"] == reason
        assert body["data"]["sources"][0]["items"] == []
        assert "hidden-secret" not in response.text


def test_system_bounds_redaction_and_path_refusal():
    items = [
        {
            "id": str(i),
            "label": "INFO",
            "text": "api_key=abcdefghij private-value " + "x" * 3000,
            "detail": "password=secretpass",
        }
        for i in range(110)
    ]
    client = TestClient(
        create_system_app({"local.logs": lambda: snapshot(items=items)}, secrets=["private-value"])
    )
    response = client.get("/api/v1/system/logs?limit=2")
    source = response.json()["data"]["sources"][0]
    assert len(source["items"]) == 2
    assert source["next_cursor"] == "2"
    assert len(source["items"][0]["text"]) <= 2048
    assert "abcdefghij" not in response.text and "private-value" not in response.text
    assert "secretpass" not in response.text
    for query in ["path=C:/secret", "limit=101", "cursor=../private", "filter=" + "x" * 129]:
        assert client.get("/api/v1/system/logs?" + query).status_code == 422
    assert client.get("/api/v1/system/logs?filter=unmatched").json()["status"] == "EMPTY"


def test_system_get_only_and_no_authority_construction():
    client = TestClient(create_system_app())
    for page in ["overview", "market-data", "infrastructure", "logs", "audit", "settings"]:
        assert client.get("/api/v1/system/" + page).status_code == 200
        for method in ["post", "put", "patch", "delete"]:
            assert getattr(client, method)("/api/v1/system/" + page).status_code == 405
    assert client.get("/api/v1/system/settings").json()["status"] == "UNAVAILABLE"


def test_settings_allowlist_and_independent_malformed_source():
    settings = [
        {"id": "log_level", "label": "Log level", "text": "INFO"},
        {"id": "api_key", "label": "Private key", "text": "must-not-leak"},
    ]
    client = TestClient(
        create_system_app({"local.settings": lambda: snapshot("local.settings", items=settings)})
    )
    response = client.get("/api/v1/system/settings")
    assert "must-not-leak" not in response.text
    assert response.json()["data"]["sources"][0]["items"] == settings[:1]
    client = TestClient(
        create_system_app(
            {
                "production.market-data": lambda: snapshot(
                    "production.market-data", items=[{"id": "1", "label": "feed", "text": object()}]
                ),
                "research.market-data": lambda: snapshot("research.market-data"),
            }
        )
    )
    body = client.get("/api/v1/system/market-data").json()
    assert body["status"] == "PARTIAL"
    assert body["data"]["sources"][0]["evidence"]["reason"] == "SOURCE_INVALID"
    assert body["data"]["sources"][1]["items"][0]["text"] == "hello"


def test_source_hard_bounds_and_unknown_owners():
    import pytest

    with pytest.raises(ValueError, match="Unsupported"):
        create_system_app({"production.logs": lambda: snapshot()})
    for items in [
        [{"id": "1", "label": "INFO", "text": "x" * 65537}],
        [{"id": str(i), "label": "INFO", "text": "line"} for i in range(1001)],
        [{"id": "1", "label": "INFO", "text": "line"}] * 2,
    ]:
        body = (
            TestClient(create_system_app({"local.logs": lambda items=items: snapshot(items=items)}))
            .get("/api/v1/system/logs")
            .json()
        )
        assert body["status"] == "UNAVAILABLE"
        assert body["data"]["sources"][0]["evidence"]["reason"] == "SOURCE_INVALID"


def test_json_credentials_are_redacted_before_system_response():
    items = [
        {
            "id": "1",
            "label": "INFO",
            "text": '{"password":"hidden-password","api_key":"abcdefghij"}',
            "detail": '{"authorization":"Basic private-credential"}',
        }
    ]
    response = TestClient(create_system_app({"local.logs": lambda: snapshot(items=items)})).get(
        "/api/v1/system/logs"
    )
    assert "hidden-password" not in response.text
    assert "abcdefghij" not in response.text
    assert "private-credential" not in response.text


def test_observation_during_callback_uses_completion_clock(monkeypatch):
    from indodax_lab.web import system_api

    before = datetime(2026, 10, 1, tzinfo=UTC)
    observed = before + timedelta(milliseconds=20)
    finished = before + timedelta(milliseconds=40)
    current = before

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return current

    observed = Clock.fromtimestamp(observed.timestamp(), UTC)
    finished = Clock.fromtimestamp(finished.timestamp(), UTC)

    monkeypatch.setattr(system_api, "datetime", Clock)

    def reader():
        nonlocal current
        current = finished
        return SourceSnapshot("local.logs", "r", observed, [])

    body = TestClient(create_system_app({"local.logs": reader})).get("/api/v1/system/logs").json()
    assert body["data"]["sources"][0]["evidence"]["status"] == "AVAILABLE"
    assert datetime.fromisoformat(body["as_of"]) == finished
    future = finished + timedelta(milliseconds=1)
    body = (
        TestClient(
            create_system_app({"local.logs": lambda: SourceSnapshot("local.logs", "r", future, [])})
        )
        .get("/api/v1/system/logs")
        .json()
    )
    assert body["data"]["sources"][0]["evidence"]["reason"] == "SOURCE_INVALID"


def test_response_completion_discards_earlier_snapshot_that_became_stale(monkeypatch):
    from indodax_lab.web import system_api

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return current

    current = Clock(2026, 10, 1, tzinfo=UTC)

    def production():
        return SourceSnapshot("production.market-data", "p1", current, [])

    def research():
        nonlocal current
        current += timedelta(seconds=61)
        return SourceSnapshot("research.market-data", "r1", current, [])

    monkeypatch.setattr(system_api, "datetime", Clock)
    body = (
        TestClient(
            create_system_app(
                {
                    "production.market-data": production,
                    "research.market-data": research,
                }
            )
        )
        .get("/api/v1/system/market-data")
        .json()
    )
    assert body["status"] == "PARTIAL"
    assert body["data"]["sources"][0]["evidence"]["reason"] == "SOURCE_STALE"
    assert body["data"]["sources"][1]["evidence"]["status"] == "AVAILABLE"


def test_notifications_page_serves_only_its_own_source():
    ok = snapshot(
        "local.notifications",
        items=[{"id": "approvals_telegram", "label": "Telegram approvals", "text": "CONFIGURED"}],
    )
    client = TestClient(create_system_app({"local.notifications": lambda: ok}))
    body = client.get("/api/v1/system/notifications").json()
    assert body["status"] == "AVAILABLE"
    assert [s["evidence"]["source"] for s in body["data"]["sources"]] == ["local.notifications"]
    assert body["data"]["sources"][0]["items"][0]["text"] == "CONFIGURED"
    assert TestClient(create_system_app()).get("/api/v1/system/notifications").json()["status"] == "UNAVAILABLE"
