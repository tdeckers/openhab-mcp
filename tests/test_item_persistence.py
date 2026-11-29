import asyncio
import json
from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from requests import HTTPError, Response

from openhab_client import OpenHABClient

START = datetime(2026, 11, 28, 8, tzinfo=timezone.utc)
END = datetime(2026, 11, 28, 10, tzinfo=timezone.utc)


@pytest.fixture
def client():
    client = OpenHABClient("http://openhab.example")
    client.session = Mock()
    response = Response()
    response.status_code = 200
    client.session.get.return_value = response
    return client


def history(client, points, **options):
    client.session.get.return_value.raw = BytesIO(json.dumps({"data": points}).encode())
    return client.get_item_persistence("Lamp", START, END, **options)


@pytest.mark.parametrize(
    ("states", "indices"),
    [
        ([], []),
        (["0"], [0]),
        (["0", "0", "0"], [0, 2]),
        (["0", "0", "1", "1", "0", "0"], [0, 2, 4, 5]),
    ],
)
def test_compact_history_preserves_transitions_and_boundaries(client, states, indices):
    points = [{"time": i, "state": value} for i, value in enumerate(states)]
    result = history(client, points)
    assert result.model_dump() == {
        "name": "Lamp",
        "data": [points[i] for i in indices],
        "truncated": False,
    }


def test_raw_tool_round_trip_preserves_duplicates_and_applies_limit(
    client, monkeypatch
):
    import openhab_mcp_server as server

    points = [
        {"time": 10, "state": "OFF"},
        {"time": 20, "state": "OFF"},
        {"time": 20, "state": "ON"},
        {"time": 30, "state": "ON"},
    ]
    client.session.get.return_value.raw = BytesIO(json.dumps({"data": points}).encode())
    monkeypatch.setattr(server, "openhab_client", client)
    _, result = asyncio.run(
        server.mcp.call_tool(
            "get_item_persistence",
            {
                "item_name": "Lamp",
                "start": "2026-11-28T09:00:00+01:00",
                "end": "2026-11-28T10:00:00Z",
                "raw": True,
                "limit": 3,
                "service_id": "rrd4j",
            },
        )
    )
    assert result == {"name": "Lamp", "data": points[:3], "truncated": True}
    client.session.get.assert_called_once_with(
        "http://openhab.example/rest/persistence/items/Lamp",
        params={
            "starttime": START.isoformat(),
            "endtime": END.isoformat(),
            "page": 0,
            "pagelength": 4,
            "serviceId": "rrd4j",
        },
        timeout=15,
        stream=True,
    )


@pytest.mark.parametrize("raw", [False, True])
def test_limit_exact_fit_and_overflow(client, raw):
    points = [{"time": i, "state": str(i)} for i in range(501)]
    for count in (500, 501):
        result = history(client, points[:count], raw=raw, limit=500)
        assert len(result.data) == 500
        assert result.truncated == (count > 500)
        assert "serviceId" not in client.session.get.call_args.kwargs["params"]


def test_compact_scan_bound_applies_before_collapse(client):
    points = [{"time": i, "state": "same"} for i in range(1001)]
    result = history(client, points)
    assert [p.time for p in result.data] == [0, 999]
    assert result.truncated
    assert client.session.get.call_args.kwargs["params"]["pagelength"] == 1001


@pytest.mark.parametrize("raw", [False, True])
def test_large_multibyte_state_cannot_exceed_response_budget(client, raw):
    result = history(
        client, [{"time": 1, "state": "ok"}, {"time": 2, "state": "ä" * 32768}], raw=raw
    )
    assert [p.state for p in result.data] == ["ok"]
    assert result.truncated


@pytest.mark.parametrize(
    "overrides",
    [
        {"start": "2026-11-28T08:00:00"},
        {"end": "nonsense"},
        {"end": START.isoformat()},
        {"end": "2026-11-27T00:00:00Z"},
        {"limit": 501},
        {"limit": 0},
        {"item_name": "../items"},
    ],
)
def test_tool_rejects_invalid_queries_before_http(client, monkeypatch, overrides):
    import openhab_mcp_server as server

    monkeypatch.setattr(server, "openhab_client", client)
    args = {"item_name": "Lamp", "start": START.isoformat(), "end": END.isoformat()}
    with pytest.raises(ToolError):
        asyncio.run(server.mcp.call_tool("get_item_persistence", args | overrides))
    client.session.get.assert_not_called()


def test_persistence_error_is_distinct_from_empty_history(client):
    client.session.get.return_value.status_code = 404
    with pytest.raises(HTTPError):
        history(client, [])


def test_stops_reading_when_backend_ignores_page_size(client):
    class MeasuredStream(BytesIO):
        def close(self):
            self.bytes_consumed = self.tell()
            super().close()

    body = json.dumps(
        {"data": [{"time": i, "state": str(i)} for i in range(20000)]}
    ).encode()
    stream = MeasuredStream(body)
    client.session.get.return_value.raw = stream
    result = client.get_item_persistence("Lamp", START, END, raw=True, limit=5)
    assert len(result.data) == 5 and result.truncated
    assert stream.closed and 0 < stream.bytes_consumed < len(body)
