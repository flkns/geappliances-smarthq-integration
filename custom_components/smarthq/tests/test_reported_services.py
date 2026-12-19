"""Entities for services a PVD28 refrigerator, PDT755 dishwasher and PHS930
range reported in a diagnostics export. Service IDs are made up."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.helpers.entity import EntityCategory

from custom_components.smarthq import _async_refresh_presence
from custom_components.smarthq.binary_sensor import (
    SmartHQAlertBinarySensor,
    async_setup_entry as binary_sensor_setup,
)
from custom_components.smarthq.const import DOMAIN
from custom_components.smarthq.select import SmartHQModeSelect, async_setup_entry as select_setup
from custom_components.smarthq.sensor import async_setup_entry as sensor_setup
from custom_components.smarthq.service_registry import (
    CMD_INTEGER_SET,
    CMD_MODE_SET,
    CMD_TEMPERATURE_SET,
    CMD_TOGGLE_SET,
    INTEGER_SERVICE,
    MODE_SERVICE,
    TEMPERATURE_SERVICE,
    TOGGLE_SERVICE,
)
from custom_components.smarthq.switch import async_setup_entry as switch_setup

from .appliance_fixtures import (
    DISHWASHER,
    DISHWASHER_ID,
    ENTRY_ID,
    FRIDGE,
    FRIDGE_ID,
    RANGE_ID,
    make_hass,
    run_platform,
    service,
    store_of,
    temperature_units,
)

MODE = "cloud.smarthq.type.mode."
DRAWER = "cloud.smarthq.device.refrigerator.convertibledrawer"
DRAWER_MODES = {3: ("Meat", 29), 4: ("Beverages", 33), 5: ("Snacks", 37), 6: ("Wine", 42)}
FILTER_MODES = ["good", "bypass", "leak", "expiringsoon", "expired", "error"]


def drawer_setpoint(n: int, active: bool) -> dict:
    label, fahrenheit = DRAWER_MODES[n]
    return service(
        f"svc-drawer-{n}", TEMPERATURE_SERVICE, "cloud.smarthq.domain.setpoint", f"{DRAWER}.mode{n}",
        cmds=[CMD_TEMPERATURE_SET],
        state={"fahrenheit": fahrenheit} if active else {},
        config={"fahrenheitMinimum": fahrenheit, "fahrenheitMaximum": fahrenheit, "label": label},
    )


def fridge_services(active_mode: int = 3) -> list:
    return [
        service("svc-icefull", TOGGLE_SERVICE, "cloud.smarthq.domain.full", "cloud.smarthq.device.icemaker.1",
                state={"on": True}),
        service("svc-filter", MODE_SERVICE, "cloud.smarthq.domain.state", "cloud.smarthq.device.waterfilter",
                state={"mode": MODE + "good"}, config={"supportedModes": [MODE + m for m in FILTER_MODES]}),
        service("svc-demand", MODE_SERVICE, "cloud.smarthq.domain.demandresponse", FRIDGE,
                cmds=[CMD_MODE_SET], state={"mode": MODE + "inapplianceloadreduction"},
                config={"supportedModes": [MODE + "off", MODE + "inapplianceloadreduction"]}),
        service("svc-drawer-mode", MODE_SERVICE, "cloud.smarthq.domain.mode.selection", DRAWER,
                cmds=[CMD_MODE_SET], state={"mode": f"{MODE}convertibledrawer.mode{active_mode}"},
                config={"supportedModes": [f"{MODE}convertibledrawer.mode{n}" for n in DRAWER_MODES]}),
        *(drawer_setpoint(n, n == active_mode) for n in DRAWER_MODES),
        service("svc-freshfood", TEMPERATURE_SERVICE, "cloud.smarthq.domain.setpoint",
                "cloud.smarthq.device.refrigerator.freshfood", cmds=[CMD_TEMPERATURE_SET],
                state={"fahrenheit": 37}, config={"fahrenheitMinimum": 34, "fahrenheitMaximum": 42}),
        service("svc-rssi", INTEGER_SERVICE, "cloud.smarthq.domain.rssi", "cloud.smarthq.device.wifi",
                state={"value": -58}, config={"integerUnits": "cloud.smarthq.type.integerunits.dbm"}),
        temperature_units(),
    ]


def range_services() -> list:
    def limits(service_id, domain, low, high):
        return service(service_id, TEMPERATURE_SERVICE, domain, "cloud.smarthq.device.oven",
                       config={"fahrenheitMinimum": low, "fahrenheitMaximum": high})

    return [
        service("svc-tone", MODE_SERVICE, "cloud.smarthq.domain.alert.tone", "cloud.smarthq.device.appliance",
                cmds=[CMD_MODE_SET], state={"mode": MODE + "continuous"},
                config={"supportedModes": [MODE + "beep", MODE + "continuous"]}),
        service("svc-volume", MODE_SERVICE, "cloud.smarthq.domain.volume", "cloud.smarthq.device.appliance",
                cmds=[CMD_MODE_SET], state={"mode": MODE + "high"},
                config={"supportedModes": [MODE + m for m in ("off", "low", "medium", "high")]}),
        limits("svc-limits", "cloud.smarthq.domain.oven.temperaturelimits", 170, 550),
        limits("svc-airfry-limits", "cloud.smarthq.domain.oven.airfry.temperaturelimits", 300, 500),
    ]


def dishwasher_services() -> list:
    return [
        service("svc-pods", INTEGER_SERVICE, "cloud.smarthq.domain.inventory", "cloud.smarthq.device.dishwasher.pod",
                cmds=[CMD_INTEGER_SET], state={"value": 12},
                config={"integerUnits": "cloud.smarthq.type.integerunits.count", "minimum": 0, "maximum": 999}),
        service("svc-fan", TOGGLE_SERVICE, "cloud.smarthq.domain.fan.fresh", DISHWASHER,
                cmds=[CMD_TOGGLE_SET], state={"on": False}),
    ]


def _hass(**kwargs):
    return make_hass({
        FRIDGE_ID: fridge_services(**kwargs),
        RANGE_ID: range_services(),
        DISHWASHER_ID: dishwasher_services(),
    }, names={FRIDGE_ID: "Fridge", RANGE_ID: "Oven", DISHWASHER_ID: "Dishwasher"})


def _name(entity) -> str:
    return getattr(entity, "_attr_name", None) or entity.entity_description.name


def _by_name(entities, device_id) -> dict:
    return {_name(e): e for e in entities if getattr(e, "_device_id", None) == device_id}


# --- refrigerator: convertible drawer -------------------------------------------------

def test_drawer_mode_select_is_named_and_uses_the_mode_labels():
    hass, entry = _hass()
    selects = _by_name(run_platform(select_setup, hass, entry), FRIDGE_ID)
    drawer = selects["Convertible Drawer Mode"]
    assert isinstance(drawer, SmartHQModeSelect)
    assert drawer.options == ["Meat", "Beverages", "Snacks", "Wine"]
    assert drawer.current_option == "Meat"

    client = hass.data[DOMAIN][ENTRY_ID]["client"]
    client.async_set_mode = AsyncMock()
    drawer.schedule_update_ha_state = MagicMock()
    asyncio.run(drawer.async_select_option("Wine"))
    client.async_set_mode.assert_awaited_once_with(FRIDGE_ID, "svc-drawer-mode", f"{MODE}convertibledrawer.mode6")


def test_fixed_drawer_setpoints_get_no_select():
    hass, entry = _hass()
    selects = _by_name(run_platform(select_setup, hass, entry), FRIDGE_ID)
    assert not [name for name in selects if "Convertible Drawer Mode " in name]
    assert "Fresh Food Setpoint" in selects


def test_drawer_setpoint_sensor_follows_the_active_mode():
    hass, entry = _hass()
    sensors = _by_name(run_platform(sensor_setup, hass, entry), FRIDGE_ID)
    setpoint = sensors["Convertible Drawer Setpoint"]
    assert setpoint.device_class == SensorDeviceClass.TEMPERATURE
    assert (setpoint.native_value, setpoint.extra_state_attributes) == (29, {"mode": "Meat"})
    assert setpoint.available

    live = store_of(hass)[FRIDGE_ID]["snapshot"]["services"]
    live["svc-drawer-3"] = {k: v for k, v in live["svc-drawer-3"].items() if k != "fahrenheit"}
    live["svc-drawer-4"]["fahrenheit"] = 33
    assert (setpoint.native_value, setpoint.extra_state_attributes) == (33, {"mode": "Beverages"})

    store_of(hass)[FRIDGE_ID]["presence"] = {"presence": "OFFLINE"}
    assert not setpoint.available


# --- refrigerator: water filter, ice bucket, signal ---------------------------------

def test_water_filter_status_sensor():
    hass, entry = _hass()
    sensors = _by_name(run_platform(sensor_setup, hass, entry), FRIDGE_ID)
    status = sensors["Water Filter Status"]
    assert status.unique_id == f"{DOMAIN}:{FRIDGE_ID}:sensor:svc-filter:mode"
    assert status.device_class == SensorDeviceClass.ENUM
    assert status.native_value == "Good"
    assert status.options == ["Good", "Bypass", "Leak", "Expiring Soon", "Expired", "Error"]
    store_of(hass)[FRIDGE_ID]["snapshot"]["services"]["svc-filter"]["mode"] = MODE + "expiringsoon"
    assert status.native_value == "Expiring Soon"


def test_ice_bucket_full_binary_sensor():
    hass, entry = _hass()
    sensors = _by_name(run_platform(binary_sensor_setup, hass, entry), FRIDGE_ID)
    full = sensors["Ice Bucket Full"]
    assert full.is_on is True
    assert full.device_class is None
    assert full.entity_category is None


def test_signal_strength_sensor():
    hass, entry = _hass()
    sensors = _by_name(run_platform(sensor_setup, hass, entry), FRIDGE_ID)
    signal = sensors["Signal Strength"]
    assert signal.native_value == -58
    assert signal.entity_category == EntityCategory.DIAGNOSTIC
    assert signal.state_class == SensorStateClass.MEASUREMENT
    assert "Rssi" not in sensors


# --- no duplicate or empty sensors ----------------------------------------------------

def test_modes_shown_by_a_select_get_no_mode_sensor():
    hass, entry = _hass()
    entities = run_platform(sensor_setup, hass, entry)
    oven = _by_name(entities, RANGE_ID)
    assert not [name for name in oven if "Mode" in name or "Tone" in name or "Volume" in name]
    fridge = _by_name(entities, FRIDGE_ID)
    assert "Temperature Units Mode" not in fridge
    # Demand response has no select, so its sensor stays.
    assert "Demand Response Mode" in fridge


def test_oven_temperature_limits_get_no_sensor():
    hass, entry = _hass()
    oven = _by_name(run_platform(sensor_setup, hass, entry), RANGE_ID)
    assert not [name for name in oven if "Temperature" in name]


# --- names ----------------------------------------------------------------------------

def test_preheat_complete_alert_name():
    hass, entry = _hass()
    alert = SmartHQAlertBinarySensor(hass, entry, RANGE_ID, "cloud.smarthq.alert.endofcycle.preheat")
    assert alert._attr_name == "Alert: Preheat Complete"


def test_dishwasher_pods_and_fan_names():
    hass, entry = _hass()
    sensors = _by_name(run_platform(sensor_setup, hass, entry), DISHWASHER_ID)
    assert sensors["Pods Remaining"].native_value == 12
    assert "Value" not in sensors
    switches = _by_name(run_platform(switch_setup, hass, entry), DISHWASHER_ID)
    assert "UltraFresh Fan" in switches


# --- presence -------------------------------------------------------------------------

def _api(presence: str, services=None):
    api = MagicMock()
    api.async_get_presence = AsyncMock(return_value={"kind": "device#presence", "presence": presence})
    api.async_get_device_item = AsyncMock(return_value={"services": services or []})
    return api


def test_reconnected_appliance_is_online_with_fresh_state():
    hass, _ = _hass()
    store = store_of(hass)
    store[DISHWASHER_ID]["presence"] = {"presence": "OFFLINE"}
    fresh = dishwasher_services()
    fresh[0]["state"] = {"value": 30}
    api = _api("ONLINE", fresh)

    assert asyncio.run(_async_refresh_presence(api, store, DISHWASHER_ID)) is True
    assert store[DISHWASHER_ID]["presence"]["presence"] == "ONLINE"
    pods = store[DISHWASHER_ID]["snapshot"]["services"]["svc-pods"]
    assert pods["value"] == 30
    assert pods["serviceDeviceType"] == "cloud.smarthq.device.dishwasher.pod"
    api.async_get_device_item.assert_awaited_once_with(DISHWASHER_ID)


def test_unchanged_or_offline_presence_reads_no_services():
    hass, _ = _hass()
    store = store_of(hass)
    api = _api("ONLINE")
    assert asyncio.run(_async_refresh_presence(api, store, FRIDGE_ID)) is False

    api = _api("OFFLINE")
    assert asyncio.run(_async_refresh_presence(api, store, FRIDGE_ID)) is True
    assert store[FRIDGE_ID]["presence"]["presence"] == "OFFLINE"
    api.async_get_device_item.assert_not_awaited()

    store["_debug_alerts"] = True
    assert asyncio.run(_async_refresh_presence(api, store, "_debug_alerts")) is False


# --- dishwasher cycle names -----------------------------------------------------------

CYCLE = "cloud.smarthq.domain.dishwasher."
CYCLE_TAILS = ["autosense", "heavy", "normal", "timed.hours.1", "rinse",
               "brand.cascade.platinumplus", "dishwasher.cleaning", "light"]
PUBLISHED = ["AutoSense", "Heavy", "Normal", "1 Hour Wash", "Rinse",
             "Cascade Platinum Plus", "Dishwasher Cleaning", "Light"]
CUSTOM = ["rinse", "brand.cascade.platinumplus", "dishwasher.cleaning", "light"]


def _cycles(published: bool) -> list:
    from custom_components.smarthq.service_registry import (
        CMD_DISHWASHER_CUSTOM_CYCLE_SET,
        DISHWASHER_CUSTOM_CYCLE_SERVICE,
    )
    from .appliance_fixtures import CMD_DISHWASHER_MODE_SET, DISHWASHER_MODE_V1, dishwasher_state

    services = [
        dishwasher_state(mode=CYCLE + "heavy"),
        *(service(f"svc-cycle-{i}", DISHWASHER_MODE_V1, CYCLE + tail, DISHWASHER,
                  cmds=[CMD_DISHWASHER_MODE_SET]) for i, tail in enumerate(CYCLE_TAILS)),
        service("svc-custom", DISHWASHER_CUSTOM_CYCLE_SERVICE, "cloud.smarthq.domain.dish.custom.cycle",
                DISHWASHER, cmds=[CMD_DISHWASHER_CUSTOM_CYCLE_SET], state={"mode": CYCLE + "rinse"},
                config={"supportedModes": [CYCLE + tail for tail in CUSTOM]}),
    ]
    if published:
        services.append(service(
            "svc-estimates", "cloud.smarthq.service.water.energy.estimates", "cloud.smarthq.domain.config.json",
            DISHWASHER, state={"disabled": True},
            config={"cycles": [{"name": name, "index": i} for i, name in enumerate(PUBLISHED)]},
        ))
    return services


def test_dishwasher_cycles_use_the_names_the_dishwasher_publishes():
    hass, entry = make_hass({DISHWASHER_ID: _cycles(published=True)}, names={DISHWASHER_ID: "Dishwasher"})
    selects = _by_name(run_platform(select_setup, hass, entry), DISHWASHER_ID)
    assert selects["Cycle"].options == sorted(PUBLISHED)
    assert selects["Cycle"].current_option == "Heavy"
    custom = selects["Custom Cycle"]
    assert custom.options == ["Rinse", "Cascade Platinum Plus", "Dishwasher Cleaning", "Light"]
    assert custom.current_option == "Rinse"


def test_dishwasher_cycle_names_without_a_published_list():
    hass, entry = make_hass({DISHWASHER_ID: _cycles(published=False)}, names={DISHWASHER_ID: "Dishwasher"})
    cycle = _by_name(run_platform(select_setup, hass, entry), DISHWASHER_ID)["Cycle"]
    assert {"1 Hour Wash", "Cascade Platinumplus", "Dishwasher Cleaning", "Autosense"} <= set(cycle.options)
    assert "1" not in cycle.options


# --- dishwasher options and stale devices -------------------------------------------


def test_only_appliances_smarthq_no_longer_reports_can_be_deleted():
    from custom_components.smarthq import async_remove_config_entry_device

    hass, entry = _hass()
    live = MagicMock(identifiers={(DOMAIN, DISHWASHER_ID)})
    stale = MagicMock(identifiers={(DOMAIN, "old-dishwasher-id")})
    assert asyncio.run(async_remove_config_entry_device(hass, entry, live)) is False
    assert asyncio.run(async_remove_config_entry_device(hass, entry, stale)) is True


# --- dishwasher cycle options ---------------------------------------------------------

ZONE = "cloud.smarthq.type.dishwasher.washzone."
TEMP = "cloud.smarthq.type.dishwasher.washtemp."
DRY = "cloud.smarthq.type.dishwasher.heateddry."
DEFAULTED = "cloud.smarthq.type.parameter.defaulted"
NORMAL_CONFIG = {  # a PDT755's Normal cycle, from a diagnostics export
    "washZoneSupported": DEFAULTED, "washZoneAvailable": [ZONE + z for z in ("both", "lower", "upper")],
    "washTempSupported": DEFAULTED, "washTempAvailable": [TEMP + t for t in ("none", "boost", "sani", "saniandboost")],
    "heatedDrySupported": DEFAULTED, "heatedDryAvailable": [DRY + d for d in ("none", "addedheat", "maxdry")],
    "bottleWashSupported": DEFAULTED, "steamSupported": DEFAULTED, "silverwareWashSupported": DEFAULTED,
    "delayStartSupported": DEFAULTED, "delayStartMinimum": 0, "delayStartMaximum": 720,
}
RINSE_CONFIG = {  # Rinse takes the wash zone, bottle jets and delay start only
    "washZoneSupported": DEFAULTED, "washZoneAvailable": [ZONE + z for z in ("both", "lower", "upper")],
    "bottleWashSupported": DEFAULTED, "delayStartSupported": DEFAULTED,
}
OPTIONS_STATE = {
    "washZone": ZONE + "both", "washTemp": TEMP + "boost", "heatedDry": DRY + "addedheat",
    "bottleWash": False, "steam": False, "silverwareWash": False, "delayStart": 0,
    "remoteEnable": True, "canStart": True,
}


def _dishwasher_options(cycle: str = "normal", options: bool = True):
    from .appliance_fixtures import CMD_DISHWASHER_MODE_SET, DISHWASHER_MODE_V1, dishwasher_state

    state = dishwasher_state(mode=CYCLE + cycle)
    if options:
        state["state"].update(OPTIONS_STATE)
    cycles = [
        service(f"svc-cycle-{name}", DISHWASHER_MODE_V1, CYCLE + name, DISHWASHER,
                cmds=[CMD_DISHWASHER_MODE_SET], config=config)
        for name, config in (("normal", NORMAL_CONFIG), ("rinse", RINSE_CONFIG))
    ]
    hass, entry = make_hass({DISHWASHER_ID: [state, *cycles]}, names={DISHWASHER_ID: "Dishwasher"})
    client = hass.data[DOMAIN][ENTRY_ID]["client"]
    client.async_set_dishwasher_mode = AsyncMock()
    selects = _by_name(run_platform(select_setup, hass, entry), DISHWASHER_ID)
    switches = _by_name(run_platform(switch_setup, hass, entry), DISHWASHER_ID)
    return hass, entry, client, selects, switches


def test_dishwasher_cycle_options_are_controls():
    hass, entry, _, selects, switches = _dishwasher_options()
    assert (selects["Wash Zone"].options, selects["Wash Zone"].current_option) == (["Both", "Lower", "Upper"], "Both")
    assert selects["Wash Temp"].options == ["None", "Boost", "Sani", "Sani and Boost"]
    assert selects["Wash Temp"].current_option == "Boost"
    assert (selects["Heated Dry"].options, selects["Heated Dry"].current_option) == (
        ["None", "Added Heat", "Max Dry"], "Added Heat")
    assert {name: switches[name].is_on for name in ("Bottle Jets", "Steam", "Silverware Jets")} == {
        "Bottle Jets": False, "Steam": False, "Silverware Jets": False}
    assert all(e.available for e in (*selects.values(), *switches.values()) if hasattr(e, "_key"))
    # No read-only copies next to the controls; the start status stays.
    sensors = _by_name(run_platform(sensor_setup, hass, entry), DISHWASHER_ID)
    binary = _by_name(run_platform(binary_sensor_setup, hass, entry), DISHWASHER_ID)
    assert not {"Wash Zone", "Wash Temp", "Heated Dry"} & set(sensors)
    assert not {"Bottle Jets", "Steam", "Silverware Jets"} & set(binary)
    assert binary["Remote Start"].is_on is True and binary["Ready to Start"].is_on is True


def test_changing_an_option_sends_the_cycle_with_its_options():
    _, _, client, selects, switches = _dishwasher_options()
    asyncio.run(selects["Heated Dry"].async_select_option("Max Dry"))
    client.async_set_dishwasher_mode.assert_awaited_once_with(
        DISHWASHER_ID, "svc-cycle-normal", CYCLE + "normal",
        options={"washZone": ZONE + "both", "washTemp": TEMP + "boost", "heatedDry": DRY + "maxdry",
                 "bottleWash": False, "steam": False, "silverwareWash": False, "delayStart": 0},
    )
    client.async_set_dishwasher_mode.reset_mock()
    asyncio.run(switches["Steam"].async_turn_on())
    assert client.async_set_dishwasher_mode.await_args.kwargs["options"]["steam"] is True
    assert client.async_set_dishwasher_mode.await_args.kwargs["options"]["heatedDry"] == DRY + "addedheat"


def test_options_the_current_cycle_does_not_take():
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    _, _, client, selects, switches = _dishwasher_options(cycle="rinse")
    assert not selects["Heated Dry"].available and not switches["Steam"].available
    assert selects["Wash Zone"].available and switches["Bottle Jets"].available
    with pytest.raises(HomeAssistantError, match="no Steam option"):
        asyncio.run(switches["Steam"].async_turn_on())
    asyncio.run(selects["Wash Zone"].async_select_option("Lower"))
    # Only what Rinse takes is sent.
    client.async_set_dishwasher_mode.assert_awaited_once_with(
        DISHWASHER_ID, "svc-cycle-rinse", CYCLE + "rinse",
        options={"washZone": ZONE + "lower", "bottleWash": False, "delayStart": 0},
    )


def test_a_refused_option_change_is_reported():
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    _, _, client, selects, _ = _dishwasher_options()
    client.async_set_dishwasher_mode.side_effect = RuntimeError("POST /v2/command -> 400: unknown field heatedDry")
    with pytest.raises(HomeAssistantError, match="400: unknown field heatedDry"):
        asyncio.run(selects["Heated Dry"].async_select_option("Max Dry"))


def test_dishwasher_options_it_does_not_report_get_no_entities():
    hass, entry, _, selects, switches = _dishwasher_options(options=False)
    assert not {"Wash Zone", "Wash Temp", "Heated Dry"} & set(selects)
    assert not {"Bottle Jets", "Steam", "Silverware Jets"} & set(switches)
    binary = _by_name(run_platform(binary_sensor_setup, hass, entry), DISHWASHER_ID)
    assert not {"Remote Start", "Ready to Start"} & set(binary)

