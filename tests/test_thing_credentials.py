from copy import deepcopy
from unittest.mock import Mock

import pytest
import requests

from models import ThingDTO
from openhab_client import OpenHABClient

MASK = "***REDACTED***"
UID = "demo:controller:home"
CHANNEL = UID + ":input"


@pytest.fixture
def backend():
    client = OpenHABClient("http://openhab.example")
    client.session = Mock()
    stored = {
        "UID": UID,
        "thingTypeUID": "demo:controller",
        "label": "Original",
        "configuration": {
            "accessCode": 123,
            "api_key": "mock-key",
            "host": "localhost",
        },
        "properties": {"serial": "001"},
        "channels": [
            {
                "uid": CHANNEL,
                "id": "input",
                "channelTypeUID": "demo:input",
                "configuration": {"pairing": "mock-channel-value", "offset": 0},
            }
        ],
    }

    def get(url, **kwargs):
        path = url.split("/rest/")[1]
        data = {
            "things": [stored],
            "things/demo%3Acontroller%3Ahome": stored,
            "thing-types/demo%3Acontroller": {
                "configParameters": [{"name": "accessCode", "context": "password"}]
            },
            "channel-types/demo%3Ainput": {
                "parameters": [{"name": "pairing", "context": "password"}]
            },
        }[path]
        return Mock(json=lambda: deepcopy(data))

    client.session.get.side_effect = get
    return client, stored


def assert_masked(thing):
    assert thing.configuration == {
        "accessCode": MASK,
        "api_key": MASK,
        "host": "localhost",
    }


def test_list_detail_and_mutation_results_mask_credentials(backend):
    client, stored = backend
    assert_masked(client.list_things().things[0])
    for thing in (
        client.get_thing(UID),
        client.create_thing(ThingDTO(**stored)),
        client.set_thing_enabled(UID, True),
    ):
        assert_masked(thing)
        assert thing.channels[0].configuration == {"pairing": MASK, "offset": 0}


def test_full_thing_edit_restores_credentials_for_exact_channel(backend):
    client, stored = backend
    edited = ThingDTO(**client.get_thing(UID).model_dump())
    edited.label = "Renamed"
    # A credential may have rotated after the read.
    stored["configuration"]["api_key"] = "mock-rotated-key"
    result = client.update_thing(UID, edited)
    payload = client.session.put.call_args.kwargs["json"]
    assert payload["label"] == "Renamed"
    assert payload["configuration"] == stored["configuration"]
    assert (
        payload["channels"][0]["configuration"]
        == stored["channels"][0]["configuration"]
    )
    assert_masked(result)
    assert edited.configuration["api_key"] == MASK


def test_config_write_preserves_masked_and_omitted_credentials(backend):
    client, stored = backend
    incoming = {"accessCode": MASK, "host": "new-host"}
    result = client.update_thing_config(UID, incoming)
    assert client.session.put.call_args.kwargs["json"] == {
        **stored["configuration"],
        "host": "new-host",
    }
    assert incoming["accessCode"] == MASK
    assert_masked(result)

    client.update_thing_config(UID, {"api_key": "mock-replacement"})
    assert client.session.put.call_args.kwargs["json"]["api_key"] == "mock-replacement"


def test_type_lookup_failure_masks_unknown_config_fields(backend):
    client, _ = backend
    get = client.session.get.side_effect

    def unavailable(url, **kwargs):
        if "/thing-types/" in url:
            raise requests.ConnectionError()
        return get(url, **kwargs)

    client.session.get.side_effect = unavailable
    assert set(client.get_thing(UID).configuration.values()) == {MASK}


def test_rejects_placeholder_without_stored_secret(backend):
    client, _ = backend
    with pytest.raises(ValueError):
        client.update_thing_config(UID, {"unknown": MASK})
    client.session.put.assert_not_called()


def test_label_only_thing_edit_keeps_omitted_configuration_and_channels(backend):
    client, _ = backend
    client.update_thing(
        UID, ThingDTO(UID=UID, thingTypeUID="demo:controller", label="Renamed")
    )
    assert client.session.put.call_args.kwargs["json"] == {
        "UID": UID,
        "thingTypeUID": "demo:controller",
        "label": "Renamed",
    }


def test_new_channel_cannot_copy_a_placeholder_from_another_channel(backend):
    client, _ = backend
    edited = ThingDTO(**client.get_thing(UID).model_dump())
    edited.channels[0].uid = UID + ":other"
    with pytest.raises(ValueError):
        client.update_thing(UID, edited)
    client.session.put.assert_not_called()


def test_channel_edit_preserves_omitted_configuration(backend):
    client, stored = backend
    edited = ThingDTO(
        UID=UID,
        thingTypeUID="demo:controller",
        channels=[{"uid": CHANNEL, "id": "input", "label": "New label"}],
    )
    client.update_thing(UID, edited)
    channel = client.session.put.call_args.kwargs["json"]["channels"][0]
    assert channel["configuration"] == stored["channels"][0]["configuration"]
    assert channel["channelTypeUID"] == "demo:input"
