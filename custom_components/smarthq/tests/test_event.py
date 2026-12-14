"""The Alert event entity: fires once per alert, learns new alert codes, skips resent alerts."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

from homeassistant.core import Event

from custom_components.smarthq.event import (
    AlertEventStoredData,
    SmartHQAlertEvent,
    _initial_event_types,
    alert_event_type,
    async_setup_entry,
)

from .appliance_fixtures import (
    DISHWASHER_ID,
    FRIDGE_ID,
    dishwasher_state,
    fridge_door,
    make_hass,
    store_of,
)

END_OF_CYCLE = "cloud.smarthq.alert.endofcycle"
DOOR_ALARM = "cloud.smarthq.alert.door.alarm.freezer"


def _entity(device_id: str = DISHWASHER_ID) -> SmartHQAlertEvent:
    hass, entry = make_hass({DISHWASHER_ID: [dishwasher_state()], FRIDGE_ID: [fridge_door()]},
                            names={DISHWASHER_ID: "Dishwasher", FRIDGE_ID: "Refrigerator"})
    entity = SmartHQAlertEvent(hass, entry, device_id, _initial_event_types(hass, entry, device_id))
    entity.async_write_ha_state = MagicMock()
    return entity


def _alert(alert_type: str, when: str | None, device_id: str = DISHWASHER_ID, active: bool = True, **body) -> Event:
    if when is not None:
        body["lastAlertTime"] = when
    body.setdefault("serialNumber", "SECRET")
    return Event("smarthq_alert", {"device_id": device_id, "alert_type": alert_type, "active": active, "data": body})


def test_event_type_is_the_alert_code():
    assert alert_event_type(END_OF_CYCLE) == "endofcycle"
    assert alert_event_type("cloud.smarthq.alert.cooktop.on") == "cooktop.on"


def test_dishwasher_starts_with_its_cycle_alerts():
    assert {"endofcycle", "pausedcycle", "ota.update"} <= set(_entity().event_types)
    assert "endofcycle" not in _entity(FRIDGE_ID).event_types


def test_alerts_already_received_are_event_types():
    hass, entry = make_hass({FRIDGE_ID: [fridge_door()]})
    store_of(hass)[FRIDGE_ID]["alerts"] = {DOOR_ALARM: {"active": True}}
    assert "door.alarm.freezer" in _initial_event_types(hass, entry, FRIDGE_ID)


def test_one_entity_per_appliance():
    hass, entry = make_hass({DISHWASHER_ID: [dishwasher_state()], FRIDGE_ID: [fridge_door()]})
    added: list = []
    asyncio.run(async_setup_entry(hass, entry, added.extend))
    assert sorted(e.unique_id for e in added) == [
        f"smarthq:{DISHWASHER_ID}:alert_event",
        f"smarthq:{FRIDGE_ID}:alert_event",
    ]
    assert all(e._attr_name == "Alert" and e.has_entity_name for e in added)


def test_alert_fires_the_event():
    entity = _entity()
    entity._handle_alert(_alert(END_OF_CYCLE, "2026-11-05T03:30:37.572Z", message="Cycle complete"))
    attributes = entity.state_attributes
    assert attributes["event_type"] == "endofcycle"
    assert attributes["alert_type"] == END_OF_CYCLE
    assert attributes["alert_time"] == "2026-11-05T03:30:37.572000+00:00"
    assert attributes["message"] == "Cycle complete"
    assert "serialNumber" not in attributes and "data" not in attributes
    assert entity.state is not None
    entity.async_write_ha_state.assert_called_once()


def test_other_appliances_and_clears_are_ignored():
    entity = _entity()
    entity._handle_alert(_alert(END_OF_CYCLE, "2026-11-05T03:30:37Z", device_id=FRIDGE_ID))
    entity._handle_alert(_alert(END_OF_CYCLE, "2026-11-05T03:30:37Z", active=False))
    assert entity.state is None
    entity.async_write_ha_state.assert_not_called()


def test_new_alert_code_is_learned():
    entity = _entity()
    entity._handle_alert(_alert("cloud.smarthq.alert.rinseaid.low", "2026-11-05T03:30:37Z"))
    assert "rinseaid.low" in entity.event_types
    assert entity.state_attributes["event_type"] == "rinseaid.low"


def test_resent_alert_fires_once_and_a_later_one_fires_again():
    entity = _entity()
    entity._handle_alert(_alert(END_OF_CYCLE, "2026-11-06T19:19:31.503Z"))
    entity._handle_alert(_alert(END_OF_CYCLE, "2026-11-06T19:19:31.503Z"))
    assert entity.async_write_ha_state.call_count == 1
    entity._handle_alert(_alert(END_OF_CYCLE, "2026-11-06T21:24:15.274Z"))
    assert entity.async_write_ha_state.call_count == 2


def test_alert_without_a_time_always_fires():
    entity = _entity()
    entity._handle_alert(_alert(END_OF_CYCLE, None))
    entity._handle_alert(_alert(END_OF_CYCLE, None))
    assert entity.async_write_ha_state.call_count == 2


def test_alert_times_survive_a_restart():
    entity = _entity()
    entity._handle_alert(_alert(END_OF_CYCLE, "2026-11-06T19:19:31.503Z"))
    entity._handle_alert(_alert("cloud.smarthq.alert.rinseaid.low", "2026-11-06T19:20:00Z"))
    stored = entity.extra_restore_state_data.as_dict()
    assert stored["last_event_type"] == "rinseaid.low"

    restarted = _entity()
    restarted.async_get_last_extra_data = AsyncMock(return_value=AlertEventStoredData.from_dict(stored))
    restarted.hass.bus.async_listen = MagicMock(return_value=lambda: None)
    restarted.async_on_remove = MagicMock()
    asyncio.run(restarted.async_added_to_hass())

    assert "rinseaid.low" in restarted.event_types
    restarted._handle_alert(_alert(END_OF_CYCLE, "2026-11-06T19:19:31.503Z"))  # resent after the restart
    restarted.async_write_ha_state.assert_not_called()
    restarted.hass.bus.async_listen.assert_called_once()


def test_stored_data_without_alert_times_still_restores():
    stored = AlertEventStoredData.from_dict({"last_event_type": "endofcycle", "last_event_attributes": None})
    assert stored is not None and stored.last_alert_times == {}
    assert AlertEventStoredData.from_dict({}) is None
