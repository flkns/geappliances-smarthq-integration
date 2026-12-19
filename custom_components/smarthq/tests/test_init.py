"""Setting up and unloading a config entry, with the API, the coordinator's
requests and the websocket mocked."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import ConfigEntryAuthFailed

from custom_components.smarthq import PLATFORMS, async_setup_entry, async_unload_entry
from custom_components.smarthq.const import DOMAIN
from custom_components.smarthq.coordinator import SmartHQCoordinator

from .appliance_fixtures import dishwasher_state, fridge_door

ENTRY_ID = "entry-1"
DEVICES = {
    "fridge-1": {
        "info": {"id": "fridge-1", "nickname": "Fridge", "model": "PVD28"},
        "item": {"services": [fridge_door()]},
        "settings": [{"id": "rule-1", "type": "BOOLEAN", "title": "Door Alerts", "current": True}],
        "presence": {"presence": "ONLINE"},
    },
    "dishwasher-1": {
        "info": {"id": "dishwasher-1", "nickname": "Dishwasher", "model": "PDT755"},
        "item": {"services": [dishwasher_state()]},
        "settings": [],
        "presence": {"presence": "OFFLINE"},
    },
}


class _Coordinator:
    def __init__(self, hass, api):
        self.data = None

    async def async_config_entry_first_refresh(self):
        self.data = DEVICES


def _hass_and_entry():
    hass = MagicMock()
    hass.data = {}
    hass.config_entries.async_forward_entry_setups = AsyncMock()
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    entry = MagicMock()
    entry.entry_id = ENTRY_ID
    entry.options = {}
    entry.data = {"auth_implementation": "smarthq", "token": {}}

    def background_task(hass, coro, name):
        coro.close()  # the settings poll would sleep for 10 minutes
        return MagicMock(done=lambda: True)

    entry.async_create_background_task = MagicMock(side_effect=background_task)
    return hass, entry


def _setup(hass, entry):
    websocket = MagicMock(spec=["start", "stop"])
    websocket.start = AsyncMock()
    websocket.stop = AsyncMock()
    unregister_llm = MagicMock()
    with patch("custom_components.smarthq.api.SmartHQApi"), \
            patch("custom_components.smarthq.SmartHQCoordinator", _Coordinator), \
            patch("custom_components.smarthq.ws_client.SmartHQWebsocket", return_value=websocket) as ws_class, \
            patch("homeassistant.helpers.llm.async_register_api", return_value=unregister_llm) as register_llm, \
            patch("custom_components.smarthq._async_setup_messaging", AsyncMock()):
        assert asyncio.run(async_setup_entry(hass, entry)) is True
    return websocket, ws_class, register_llm, unregister_llm


def test_setup_loads_the_appliances_and_starts_the_websocket():
    hass, entry = _hass_and_entry()
    websocket, ws_class, register_llm, _ = _setup(hass, entry)

    store = hass.data[DOMAIN][ENTRY_ID]["store"]
    assert list(store) == ["fridge-1", "dishwasher-1"]
    door = store["fridge-1"]["snapshot"]["services"]["svc-door"]
    assert door["serviceType"] == "cloud.smarthq.service.door" and door["bottomOpen"] is False
    assert store["fridge-1"]["settings"][0]["title"] == "Door Alerts"
    assert store["dishwasher-1"]["presence"] == {"presence": "OFFLINE"}

    assert set(ws_class.call_args.kwargs["device_ids"]) == {"fridge-1", "dishwasher-1"}
    websocket.start.assert_awaited_once()
    hass.config_entries.async_forward_entry_setups.assert_awaited_once_with(entry, PLATFORMS)
    actions = {call.args[1] for call in hass.services.async_register.call_args_list}
    assert {"diagnose", "dump", "alert_snapshot", "set_cavity_light_mode"} <= actions
    register_llm.assert_called_once()


def test_unload_stops_the_websocket_and_cleans_up():
    hass, entry = _hass_and_entry()
    websocket, _, _, unregister_llm = _setup(hass, entry)

    assert asyncio.run(async_unload_entry(hass, entry)) is True
    hass.config_entries.async_unload_platforms.assert_awaited_once_with(entry, PLATFORMS)
    websocket.stop.assert_awaited_once()
    assert ENTRY_ID not in hass.data[DOMAIN]
    unregister_llm.assert_called_once()  # the last entry is gone


def test_an_auth_error_asks_to_sign_in_again():
    api = MagicMock()
    api.async_list_devices = AsyncMock(side_effect=RuntimeError("GET /v2/device -> 401: unauthorized"))
    coordinator = object.__new__(SmartHQCoordinator)
    coordinator.api = api
    with pytest.raises(ConfigEntryAuthFailed):
        asyncio.run(coordinator._async_update_data())
