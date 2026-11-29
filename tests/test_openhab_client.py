import asyncio

from models import Item, ItemMetadata
from openhab_client import OpenHABClient


class FakeResponse:
    def __init__(self, json_data=None, status_code=200, content=b"{}"):
        self._json_data = json_data
        self.status_code = status_code
        self.content = content

    def json(self):
        return self._json_data

    def raise_for_status(self):
        return None


class RecordingSession:
    def __init__(self):
        self.headers = {}
        self.requests = []
        self.next_get = FakeResponse(
            {
                "type": "String",
                "name": "TestItem",
            }
        )
        self.next_put = FakeResponse()

    def get(self, url, **kwargs):
        self.requests.append(("GET", url, kwargs))
        return self.next_get

    def post(self, url, **kwargs):
        self.requests.append(("POST", url, kwargs))
        return FakeResponse()

    def put(self, url, **kwargs):
        self.requests.append(("PUT", url, kwargs))
        return self.next_put


def _client_with_session(session):
    client = OpenHABClient("http://openhab.example")
    client.session = session
    return client


def test_create_item_excludes_metadata_from_payload():
    session = RecordingSession()
    client = _client_with_session(session)
    item = Item(
        name="TestItem",
        metadata={"semantics": ItemMetadata(value="Point", config={"relatesTo": "x"})},
    )

    client.create_item(item)

    put_request = session.requests[0]
    assert put_request[0] == "PUT"
    assert put_request[2]["json"] == {
        "type": "String",
        "name": "TestItem",
        "state": None,
        "label": None,
        "tags": [],
        "groupNames": [],
    }


def test_get_item_metadata_fetches_all_namespaces_from_item_endpoint():
    session = RecordingSession()
    session.next_get = FakeResponse(
        {
            "type": "String",
            "name": "TestItem",
            "metadata": {
                "semantics": {"value": "Point", "config": {"isPointOf": "Kitchen"}},
                "homekit": {"value": "Lighting", "config": {}},
            },
        }
    )
    client = _client_with_session(session)

    metadata = client.get_item_metadata("TestItem")

    assert session.requests == [
        (
            "GET",
            "http://openhab.example/rest/items/TestItem",
            {"params": {"metadata": ".*"}},
        )
    ]
    assert metadata["semantics"] == ItemMetadata(
        value="Point", config={"isPointOf": "Kitchen"}
    )
    assert metadata["homekit"] == ItemMetadata(value="Lighting", config={})


def test_get_item_metadata_fetches_specific_namespace_from_item_endpoint():
    session = RecordingSession()
    session.next_get = FakeResponse(
        {
            "type": "String",
            "name": "TestItem",
            "metadata": {"semantics": {"value": "Point", "config": {"relatesTo": "x"}}},
        }
    )
    client = _client_with_session(session)

    metadata = client.get_item_metadata("TestItem", namespace="semantics")

    assert session.requests == [
        (
            "GET",
            "http://openhab.example/rest/items/TestItem",
            {"params": {"metadata": "semantics"}},
        )
    ]
    assert metadata == {
        "semantics": ItemMetadata(value="Point", config={"relatesTo": "x"})
    }


def test_list_metadata_namespaces_uses_namespaces_endpoint():
    session = RecordingSession()
    session.next_get = FakeResponse(["homekit", "semantics"])
    client = _client_with_session(session)

    namespaces = client.list_metadata_namespaces("TestItem")

    assert session.requests == [
        (
            "GET",
            "http://openhab.example/rest/items/TestItem/metadata/namespaces",
            {},
        )
    ]
    assert namespaces == ["homekit", "semantics"]


def test_state_update_uses_state_endpoint_and_returns_observed_item():
    session = RecordingSession()
    client = _client_with_session(session)
    result = client.update_item_state("TestItem", "ON")
    assert result.name == "TestItem"
    assert [request for request in session.requests if request[0] != "GET"] == [
        (
            "PUT",
            "http://openhab.example/rest/items/TestItem/state",
            {"data": "ON", "headers": {"Content-Type": "text/plain"}},
        )
    ]


def test_mcp_command_uses_command_endpoint_and_reports_acceptance(monkeypatch):
    import openhab_mcp_server as server

    session = RecordingSession()
    monkeypatch.setattr(server, "openhab_client", _client_with_session(session))
    result = asyncio.run(
        server.mcp.call_tool("send_command", {"item_name": "TestItem", "command": "ON"})
    )
    assert result[1]["result"] is True
    assert session.requests == [
        (
            "POST",
            "http://openhab.example/rest/items/TestItem",
            {"data": "ON", "headers": {"Content-Type": "text/plain"}},
        )
    ]


def test_mcp_partial_item_edit_preserves_group_definition(monkeypatch):
    import openhab_mcp_server as server

    session = RecordingSession()
    stored = {
        "name": "PowerGroup",
        "type": "Group",
        "groupType": "Number:Power",
        "function": {"name": "SUM"},
        "category": "energy",
        "label": "Old label",
        "tags": ["Equipment"],
        "groupNames": ["Room"],
    }
    session.next_get = FakeResponse(
        {**stored, "state": "12 W", "editable": True, "members": []}
    )
    monkeypatch.setattr(server, "openhab_client", _client_with_session(session))
    asyncio.run(
        server.mcp.call_tool(
            "update_item",
            {"item_name": "PowerGroup", "item": {"label": "New label"}},
        )
    )
    assert session.requests[1][2]["json"] == {**stored, "label": "New label"}


def test_update_item_applies_explicit_empty_values_without_defaulting_type():
    session = RecordingSession()
    session.next_get = FakeResponse(
        {
            "name": "Lamp",
            "type": "Switch",
            "label": "Old",
            "tags": ["Light"],
            "groupNames": ["Room"],
        }
    )
    client = _client_with_session(session)
    client.update_item("Lamp", Item(name="Lamp", label="", tags=[], groupNames=[]))
    assert session.requests[1][2]["json"] == {
        "name": "Lamp",
        "type": "Switch",
        "label": "",
        "tags": [],
        "groupNames": [],
    }
