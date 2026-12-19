"""Diagnostics export: services next to their entities, with personal data redacted."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from custom_components.smarthq.const import DOMAIN
from custom_components.smarthq.diagnostics import (
    REDACTED,
    async_get_config_entry_diagnostics,
    async_get_device_diagnostics,
    entity_ids_by_service,
    redact,
)
from custom_components.smarthq.tests.appliance_fixtures import (
    fridge_door,
    fridge_water_meter,
    make_hass,
    service,
    store_of,
    temperature_units,
)

# Made-up IDs shaped like SmartHQ's: long, hexadecimal.
FRIDGE = "0123456789abcdef" * 4
OTHER = "fedcba9876543210" * 4
RULE = "5f0e7d1c-2b3a-4c5d-8e9f-0a1b2c3d4e5f"


def _entity(unique_id, entity_id, disabled_by=None):
    return SimpleNamespace(unique_id=unique_id, entity_id=entity_id, disabled_by=disabled_by)


ENTITIES = [
    _entity(f"{FRIDGE}_svc-door_door", "binary_sensor.fridge_door"),
    _entity(f"{FRIDGE}_svc-door_door_bottomOpen", "binary_sensor.fridge_freezer_door"),
    _entity(f"{FRIDGE}_svc-water_integer", "sensor.fridge_water_meter"),
    _entity(f"{FRIDGE}_{RULE}_setting", "switch.fridge_door_alarm_notification"),
    _entity(f"{DOMAIN}:{FRIDGE}:alert:door.alarm.freezer", "binary_sensor.fridge_alert_freezer_door_alarm"),
    _entity(f"{DOMAIN}:{FRIDGE}:alert_event", "event.fridge_alert", disabled_by="user"),
    _entity(f"{OTHER}_svc-door_door", "binary_sensor.other_door"),
]

STATES = {
    "binary_sensor.fridge_door": SimpleNamespace(
        state="off", attributes={"friendly_name": "Fridge Door"}),
    "binary_sensor.fridge_freezer_door": SimpleNamespace(
        state="off", attributes={"friendly_name": "Fridge Freezer Door"}),
    "sensor.fridge_water_meter": SimpleNamespace(
        state="1.64", attributes={"friendly_name": "Fridge Water Meter", "unit_of_measurement": "gal"}),
    "switch.fridge_door_alarm_notification": SimpleNamespace(
        state="on", attributes={"friendly_name": "Fridge Door Alarm Notification"}),
}


def _hass():
    hass, entry = make_hass(
        {
            FRIDGE: [fridge_door(), fridge_water_meter(210), temperature_units()],
            OTHER: [fridge_door()],
        },
        names={FRIDGE: "Fridge", OTHER: "Garage Fridge"},
        settings={FRIDGE: [{"id": RULE, "type": "BOOLEAN", "title": "Door Alarm", "current": True}]},
    )
    hass.states.get = STATES.get
    store = store_of(hass)
    store[FRIDGE]["info"].update(id=FRIDGE, firmwareRevision="1.2.3", serialNumber="SN-123")
    store[FRIDGE]["presence"] = {"presence": "ONLINE", "macAddress": "00:11:22:33:44:55"}
    store[FRIDGE]["alerts"] = {
        "cloud.smarthq.alert.door.alarm.freezer": {
            "active": True, "last_ts": "2026-12-01T10:00:00Z", "message": "",
            "raw": {"alertId": RULE, "deviceId": FRIDGE},
        },
    }
    store["_debug_alerts"] = True  # Flags in the store are not appliances.
    return hass, entry


def _run(coro_fn, *args):
    with patch("custom_components.smarthq.diagnostics.er") as registry:
        registry.async_entries_for_config_entry.return_value = ENTITIES
        return asyncio.run(coro_fn(*args))


def test_redact_hides_personal_data_and_opaque_ids():
    data = {
        "serialNumber": "SN-1", "macAddress": "00:11", "wifiMac": "00:22", "email": "a@b.c",
        "refresh_token": "x", "ssid": "home", "deviceId": FRIDGE, "ruleId": RULE,
        "modeId": "3", "presence": "ONLINE", "nested": [{"userId": OTHER, "on": True}],
        "units": ("a", "b"), "when": SimpleNamespace(x=1),
    }
    out = redact(data)
    for key in ("serialNumber", "macAddress", "wifiMac", "email", "refresh_token", "ssid", "deviceId", "ruleId"):
        assert out[key] == REDACTED, key
    assert out["modeId"] == "3"  # Short IDs are not identifying.
    assert out["presence"] == "ONLINE"
    assert out["nested"] == [{"userId": REDACTED, "on": True}]
    assert out["units"] == ["a", "b"]
    assert isinstance(out["when"], str)
    assert redact({"serialNumber": None}) == {"serialNumber": None}


def test_entry_diagnostics_lists_services_with_their_entities():
    hass, entry = _hass()
    result = _run(async_get_config_entry_diagnostics, hass, entry)

    assert [dev["nickname"] for dev in result["devices"]] == ["Fridge", "Garage Fridge"]
    fridge = result["devices"][0]
    assert fridge["model"] == "TEST"
    assert fridge["firmware"] == "1.2.3"
    assert fridge["presence"] == {"presence": "ONLINE", "macAddress": REDACTED}

    door, water, units = fridge["services"]
    assert door["type"] == "cloud.smarthq.service.door"
    assert door["device"] == "cloud.smarthq.device.refrigerator"
    assert door["state"]["bottomOpen"] is False
    assert "serviceType" not in door["state"]
    assert door["entities"] == [
        "binary_sensor.fridge_door (Fridge Door): off",
        "binary_sensor.fridge_freezer_door (Fridge Freezer Door): off",
    ]
    assert water["config"] == {"integerUnits": "cloud.smarthq.type.integerunits.ounces.fluid"}
    assert water["entities"] == ["sensor.fridge_water_meter (Fridge Water Meter): 1.64 gal"]
    assert units["supported_commands"] == ["cloud.smarthq.command.mode.set"]
    assert units["entities"] == []
    assert fridge["services_without_entities"] == [
        "cloud.smarthq.service.mode | cloud.smarthq.domain.temperatureunits | cloud.smarthq.device.appliance"
    ]

    assert fridge["settings"] == [{
        "id": REDACTED, "type": "BOOLEAN", "title": "Door Alarm", "current": True,
        "entities": ["switch.fridge_door_alarm_notification (Fridge Door Alarm Notification): on"],
    }]
    assert fridge["alerts"] == {"cloud.smarthq.alert.door.alarm.freezer": {
        "active": True, "last_alert": "2026-12-01T10:00:00Z", "message": "",
    }}
    assert fridge["other_entities"] == [
        "binary_sensor.fridge_alert_freezer_door_alarm (not loaded)",
        "event.fridge_alert (disabled)",
    ]
    # The other fridge's entity is not mixed in.
    assert result["devices"][1]["services"][0]["entities"] == ["binary_sensor.other_door (not loaded)"]


def test_entry_diagnostics_leave_out_ids_and_serials():
    hass, entry = _hass()
    text = json.dumps(_run(async_get_config_entry_diagnostics, hass, entry))
    for secret in (FRIDGE, OTHER, RULE, "SN-123", "00:11:22:33:44:55"):
        assert secret not in text


def test_service_seen_only_on_the_websocket_is_listed():
    hass, entry = _hass()
    store_of(hass)[FRIDGE]["snapshot"]["services"]["svc-new"] = {
        "serviceType": "cloud.smarthq.service.toggle",
        "domainType": "cloud.smarthq.domain.sabbath",
        "serviceDeviceType": "cloud.smarthq.device.refrigerator",
        "on": False,
    }
    fridge = _run(async_get_config_entry_diagnostics, hass, entry)["devices"][0]
    new = fridge["services"][-1]
    assert new["domain"] == "cloud.smarthq.domain.sabbath"
    assert new["state"] == {"on": False}
    assert new["supported_commands"] == []


def test_snapshot_raw_is_preferred_for_config_and_commands():
    hass, entry = _hass()
    store = store_of(hass)
    store[FRIDGE]["snapshot"]["raw"] = {"services": [
        service("svc-water", "cloud.smarthq.service.integer", "cloud.smarthq.domain.water",
                "cloud.smarthq.device.meter", config={"integerUnits": "from-raw"}),
    ]}
    fridge = _run(async_get_config_entry_diagnostics, hass, entry)["devices"][0]
    water = fridge["services"][0]
    assert water["config"] == {"integerUnits": "from-raw"}
    # Live state comes from the store, which the websocket keeps current.
    assert water["state"] == {"value": 210}


def test_device_diagnostics():
    hass, entry = _hass()
    device = MagicMock()
    device.identifiers = {(DOMAIN, FRIDGE)}
    result = _run(async_get_device_diagnostics, hass, entry, device)
    assert result["nickname"] == "Fridge"
    assert len(result["services"]) == 3

    device.identifiers = {(DOMAIN, "unknown"), ("other_domain", FRIDGE)}
    assert _run(async_get_device_diagnostics, hass, entry, device) == {
        "error": "This appliance is not loaded."
    }


def test_entity_ids_by_service_matches_whole_ids():
    hass, entry = _hass()
    entities = [
        _entity(f"{FRIDGE}_svc-1_toggle", "switch.one"),
        _entity(f"{FRIDGE}_svc-10_toggle", "switch.ten"),
        _entity(f"{DOMAIN}:{FRIDGE}:sensor:svc-1:value", "sensor.one"),
    ]
    with patch("custom_components.smarthq.diagnostics.er") as registry:
        registry.async_entries_for_config_entry.return_value = entities
        mapping = entity_ids_by_service(hass, entry, FRIDGE, ["svc-1", "svc-10", "svc-2"])
    assert mapping == {
        "svc-1": ["sensor.one", "switch.one"],
        "svc-10": ["switch.ten"],
        "svc-2": [],
    }


def test_cycle_services_are_credited_to_the_select_built_from_them():
    """The cycle select's unique ID names no cycle service; its _all_svcs does."""
    from custom_components.smarthq.tests.appliance_fixtures import dishwasher_cycle, dishwasher_state

    dishwasher = "00112233445566778899aabbccddeeff" * 2
    hass, entry = make_hass({dishwasher: [
        dishwasher_state(), dishwasher_cycle("normal"), dishwasher_cycle("heavy"),
    ]}, names={dishwasher: "Dishwasher"})
    hass.states.get = {}.get
    cycles = [{"serviceId": "svc-cycle-normal"}, {"serviceId": "svc-cycle-heavy"}]
    select = SimpleNamespace(entity_id="select.dishwasher_cycle",
                             unique_id=f"{dishwasher}_{dishwasher}_dishwasher_mode", _all_svcs=cycles)
    elsewhere = SimpleNamespace(entity_id="select.other_cycle",
                                unique_id=f"{OTHER}_{OTHER}_dishwasher_mode", _all_svcs=cycles)
    platforms = [
        SimpleNamespace(config_entry=entry, entities={
            select.entity_id: select, elsewhere.entity_id: elsewhere,
            "button.dishwasher_start_cycle": SimpleNamespace(
                entity_id="button.dishwasher_start_cycle", unique_id=f"{dishwasher}_svc-dw-state_start"),
        }),
        SimpleNamespace(config_entry=SimpleNamespace(entry_id="another-entry"), entities={
            "select.x": SimpleNamespace(entity_id="select.x", unique_id=f"{dishwasher}_x", _all_svcs=cycles),
        }),
    ]
    registry_entries = [
        _entity(select.unique_id, select.entity_id),
        _entity(f"{dishwasher}_svc-dw-state_start", "button.dishwasher_start_cycle"),
    ]
    with patch("custom_components.smarthq.diagnostics.er") as registry, \
            patch("custom_components.smarthq.diagnostics.entity_platform") as platform_helper:
        registry.async_entries_for_config_entry.return_value = registry_entries
        platform_helper.async_get_platforms.return_value = platforms
        data = asyncio.run(async_get_config_entry_diagnostics(hass, entry))["devices"][0]
        mapping = entity_ids_by_service(
            hass, entry, dishwasher, ["svc-dw-state", "svc-cycle-normal", "svc-cycle-heavy"])

    assert [svc["entities"] for svc in data["services"]] == [
        ["button.dishwasher_start_cycle (not loaded)"],
        ["select.dishwasher_cycle (not loaded)"],
        ["select.dishwasher_cycle (not loaded)"],
    ]
    assert data["services_without_entities"] == []
    assert data["other_entities"] == []
    assert mapping == {
        "svc-dw-state": ["button.dishwasher_start_cycle"],
        "svc-cycle-normal": ["select.dishwasher_cycle"],
        "svc-cycle-heavy": ["select.dishwasher_cycle"],
    }


def test_export_shows_what_the_calculated_metrics_endpoint_returns():
    from unittest.mock import AsyncMock

    hass, entry = _hass()
    api = hass.data[DOMAIN]["test-entry"]["api"]
    api.async_get_instant_metrics = AsyncMock(side_effect=lambda did: (
        {"data": [{"deviceId": did, "power": 85.5}]} if did == FRIDGE else {}))
    devices = _run(async_get_config_entry_diagnostics, hass, entry)["devices"]
    assert devices[0]["calculated_metrics"] == {"data": [{"deviceId": REDACTED, "power": 85.5}]}
    assert devices[1]["calculated_metrics"] == {}

    api.async_get_instant_metrics = AsyncMock(side_effect=RuntimeError("POST -> 400: bad body"))
    devices = _run(async_get_config_entry_diagnostics, hass, entry)["devices"]
    assert devices[0]["calculated_metrics"] == {"error": "RuntimeError: POST -> 400: bad body"}
