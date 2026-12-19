"""Startup reads the appliances in parallel; a reconnect reads them again."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.smarthq.coordinator import SmartHQCoordinator
from custom_components.smarthq.ws_client import SmartHQWebsocket

from .appliance_fixtures import (
    ALL_DOORS_CLOSED,
    DISHWASHER_ID,
    FRIDGE_ID,
    dishwasher_state,
    fridge_door,
    make_hass,
    store_of,
)

FREEZER_ALARM = "cloud.smarthq.alert.door.alarm.freezer"


def test_appliances_load_in_parallel_and_a_failing_one_is_skipped():
    in_flight = peak = 0

    async def slow(value):
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        if isinstance(value, Exception):
            raise value
        return value

    api = MagicMock()
    api.async_list_devices = AsyncMock(return_value=[
        {"deviceId": "a", "nickname": "A"}, {"deviceId": "b"}, {"deviceId": "broken"}, {"nickname": "no id"},
    ])
    api.async_get_device_item = lambda did: slow(
        RuntimeError("500") if did == "broken" else {"services": [{"serviceId": f"{did}-1"}]})
    api.get_device_settings = lambda did: slow([])
    api.async_get_presence = lambda did: slow(
        RuntimeError("timeout") if did == "b" else {"presence": "ONLINE"})
    coordinator = object.__new__(SmartHQCoordinator)
    coordinator.api = api

    data = asyncio.run(coordinator._async_update_data())

    assert list(data) == ["a", "b"]  # the account's order; the broken one is skipped
    assert data["a"]["info"]["nickname"] == "A"
    assert data["a"]["presence"] == {"presence": "ONLINE"}
    assert data["b"]["presence"] == {}  # presence is optional
    assert data["a"]["item"] == {"services": [{"serviceId": "a-1"}]}
    assert peak > 3


def test_concurrent_first_requests_share_one_oauth_session():
    from custom_components.smarthq.api import SmartHQApi

    api = SmartHQApi(MagicMock(), MagicMock())

    async def implementation(hass, entry):
        await asyncio.sleep(0.01)
        return MagicMock()

    async def both():
        return await asyncio.gather(api._oauth_session(), api._oauth_session())

    flow = "custom_components.smarthq.api.config_entry_oauth2_flow"
    with patch(f"{flow}.async_get_config_entry_implementation", side_effect=implementation), \
            patch(f"{flow}.OAuth2Session", side_effect=lambda *args: MagicMock()) as session:
        first, second = asyncio.run(both())
    assert first is second
    assert session.call_count == 1


def _websocket(api):
    hass, _ = make_hass({
        FRIDGE_ID: [fridge_door({**ALL_DOORS_CLOSED, "bottomOpen": True})],
        DISHWASHER_ID: [dishwasher_state()],
    })
    store = store_of(hass)
    store[FRIDGE_ID]["alerts"] = {FREEZER_ALARM: {"active": True}}
    store[DISHWASHER_ID]["presence"] = {"presence": "OFFLINE"}
    return SmartHQWebsocket(MagicMock(), api=api, device_ids=[FRIDGE_ID, DISHWASHER_ID], store=store), store


def test_reconnect_reads_each_appliance_again():
    items = {FRIDGE_ID: {"services": [fridge_door()]}, DISHWASHER_ID: {"services": [dishwasher_state()]}}
    api = MagicMock()
    api.async_get_device_item = AsyncMock(side_effect=lambda did: items[did])
    api.async_get_presence = AsyncMock(return_value={"presence": "ONLINE"})
    websocket, store = _websocket(api)

    with patch("custom_components.smarthq.ws_client.async_dispatcher_send") as send:
        asyncio.run(websocket._resync())

    # The freezer door closed while the socket was down.
    assert store[FRIDGE_ID]["snapshot"]["services"]["svc-door"]["bottomOpen"] is False
    assert store[FRIDGE_ID]["alerts"][FREEZER_ALARM]["active"] is False
    assert store[DISHWASHER_ID]["presence"]["presence"] == "ONLINE"
    assert send.call_count == 2


def test_one_failing_appliance_does_not_stop_the_resync():
    async def item(did):
        if did == DISHWASHER_ID:
            return {"services": [dishwasher_state()]}
        raise RuntimeError("500")

    api = MagicMock()
    api.async_get_device_item = AsyncMock(side_effect=item)
    api.async_get_presence = AsyncMock(return_value={"presence": "ONLINE"})
    websocket, store = _websocket(api)

    with patch("custom_components.smarthq.ws_client.async_dispatcher_send") as send:
        asyncio.run(websocket._resync())

    assert store[FRIDGE_ID]["alerts"][FREEZER_ALARM]["active"] is True  # untouched
    assert store[DISHWASHER_ID]["presence"]["presence"] == "ONLINE"
    assert send.call_count == 1


class _Socket:
    """A websocket that closes at once."""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration

    async def send_json(self, data):
        pass


def test_only_a_reconnect_triggers_the_resync():
    api = MagicMock()
    api.async_get_websocket_endpoint = AsyncMock(return_value="wss://example.invalid/ws")
    websocket, _ = _websocket(api)
    websocket._session = MagicMock(ws_connect=lambda *args, **kwargs: _Socket())
    connects = 0

    async def subscribe(ws):
        nonlocal connects
        connects += 1

    async def resync():
        websocket._stopped.set()

    with patch.object(websocket, "_subscribe_all", side_effect=subscribe), \
            patch.object(websocket, "_resync", side_effect=resync) as read_again:
        asyncio.run(asyncio.wait_for(websocket._runner(), timeout=5))

    assert connects == 2
    read_again.assert_called_once()


def test_connection_sensor_follows_presence():
    from custom_components.smarthq.binary_sensor import async_setup_entry as binary_sensor_setup
    from .appliance_fixtures import run_platform

    hass, entry = make_hass({FRIDGE_ID: [fridge_door()]})
    store = store_of(hass)
    store[FRIDGE_ID]["presence"] = {
        "presence": "ONLINE", "history": [{"presenceTime": "2026-12-19T09:54:20Z", "presence": "ONLINE"}],
    }
    (connection,) = [e for e in run_platform(binary_sensor_setup, hass, entry)
                     if (e.unique_id or "").endswith(":connection")]
    assert connection.device_class == "connectivity"
    assert connection.is_on is True
    assert connection.extra_state_attributes == {"last_change": "2026-12-19T09:54:20Z"}
    store[FRIDGE_ID]["presence"] = {"presence": "OFFLINE"}
    assert connection.is_on is False
    store[FRIDGE_ID]["presence"] = {}
    assert connection.is_on is None
