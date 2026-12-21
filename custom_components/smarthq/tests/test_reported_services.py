"""Entities for services a PVD28 refrigerator, PDT755 dishwasher and PHS930
range reported in a diagnostics export. Service IDs are made up."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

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
    CYCLETIMER_SERVICE,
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
    # No delayStart: the cloud answers it with 400 "extraneous key [delayStart] is not permitted".
    client.async_set_dishwasher_mode.assert_awaited_once_with(
        DISHWASHER_ID, "svc-cycle-normal", CYCLE + "normal",
        options={"washZone": ZONE + "both", "washTemp": TEMP + "boost", "heatedDry": DRY + "maxdry",
                 "bottleWash": False, "steam": False, "silverwareWash": False},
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
        options={"washZone": ZONE + "lower", "bottleWash": False},
    )


def test_a_refused_option_change_is_reported():
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    _, _, client, selects, _ = _dishwasher_options()
    client.async_set_dishwasher_mode.side_effect = RuntimeError("POST /v2/command -> 400: unknown field heatedDry")
    with pytest.raises(HomeAssistantError, match="400: unknown field heatedDry"):
        asyncio.run(selects["Heated Dry"].async_select_option("Max Dry"))


REFUSAL = ('POST https://client.mysmarthq.com/v2/command -> 400: {{"reason":"#/command: extraneous key [{}] '
           'is not permitted\\n","code":400,"resource":"/v2/command","kind":"error",'
           '"message":"JSONSchema Failed Validation"}}')


def test_a_key_the_cloud_refuses_is_left_out():
    _, _, client, _, switches = _dishwasher_options()
    client.async_set_dishwasher_mode.side_effect = [RuntimeError(REFUSAL.format("steam")), None]
    asyncio.run(switches["Silverware Jets"].async_turn_on())
    first, second = (call.kwargs["options"] for call in client.async_set_dishwasher_mode.await_args_list)
    assert first["steam"] is False and second.keys() == first.keys() - {"steam"}
    assert second["silverwareWash"] is True


def test_the_cloud_refusing_the_option_itself_is_reported():
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    _, _, client, _, switches = _dishwasher_options()
    client.async_set_dishwasher_mode.side_effect = RuntimeError(REFUSAL.format("silverwareWash"))
    with pytest.raises(HomeAssistantError, match=r"Silverware Jets change: .*extraneous key \[silverwareWash\]"):
        asyncio.run(switches["Silverware Jets"].async_turn_on())
    assert client.async_set_dishwasher_mode.await_count == 1


def test_no_option_change_while_a_delayed_start_counts_down():
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    hass, _, client, selects, switches = _dishwasher_options()
    services = store_of(hass)[DISHWASHER_ID]["snapshot"]["services"]
    services["svc-delay"] = {"serviceType": CYCLETIMER_SERVICE, "domainType": "cloud.smarthq.domain.delay",
                             "secondsRemaining": 0, "paused": False}
    asyncio.run(switches["Silverware Jets"].async_turn_on())  # no delay set
    assert client.async_set_dishwasher_mode.await_count == 1
    services["svc-delay"]["secondsRemaining"] = 3600
    with pytest.raises(HomeAssistantError, match="waiting for a delayed start"):
        asyncio.run(selects["Heated Dry"].async_select_option("Max Dry"))
    assert client.async_set_dishwasher_mode.await_count == 1


def test_dishwasher_options_it_does_not_report_get_no_entities():
    hass, entry, _, selects, switches = _dishwasher_options(options=False)
    assert not {"Wash Zone", "Wash Temp", "Heated Dry"} & set(selects)
    assert not {"Bottle Jets", "Steam", "Silverware Jets"} & set(switches)
    binary = _by_name(run_platform(binary_sensor_setup, hass, entry), DISHWASHER_ID)
    assert not {"Remote Start", "Ready to Start"} & set(binary)



# --- running, values reported later, firmware ----------------------------------------

def test_dishwasher_running_sensor():
    from .appliance_fixtures import dishwasher_state

    hass, entry = make_hass({DISHWASHER_ID: [dishwasher_state()]}, names={DISHWASHER_ID: "Dishwasher"})
    running = _by_name(run_platform(binary_sensor_setup, hass, entry), DISHWASHER_ID)["Running"]
    assert running.device_class == "running"
    state = store_of(hass)[DISHWASHER_ID]["snapshot"]["services"]["svc-dw-state"]
    assert running.is_on is False  # off, cycle inactive
    for status, indication, expected in (
        ("running", "cycle.active", True),
        ("paused", "cycle.active", True),     # a paused cycle is still under way
        ("delayed", "cycle.inactive", False),  # waiting for a delayed start
        ("idle", "cycle.inactive", False),
    ):
        state["runStatus"] = f"cloud.smarthq.type.runstatus.{status}"
        state["cycleIndication"] = f"cloud.smarthq.type.dishwasher.cycle.indication.{indication}"
        assert running.is_on is expected, status
    store_of(hass)[DISHWASHER_ID]["presence"] = {"presence": "OFFLINE"}
    assert not running.available


def _setup_capturing_listeners(setup, module, hass, entry):
    """Run a platform setup; return its entities and its device-update listeners."""
    added, listeners = [], {}

    def connect(hass, signal, target):
        listeners[signal] = target
        return lambda: None

    with patch(f"custom_components.smarthq.{module}.async_dispatcher_connect", side_effect=connect), \
            patch("custom_components.smarthq.binary_sensor.er") as registry:
        registry.async_entries_for_config_entry.return_value = []
        asyncio.run(setup(hass, entry, lambda entities, **kwargs: added.extend(entities)))
    return added, listeners


def test_a_value_reported_later_gets_its_sensor_then():
    timer = service("svc-timer", CYCLETIMER_SERVICE, "cloud.smarthq.domain.cycle", DISHWASHER,
                    state={"paused": False, "secondsRemaining": 0})
    hass, entry = make_hass({DISHWASHER_ID: [timer]}, names={DISHWASHER_ID: "Dishwasher"})
    added, listeners = _setup_capturing_listeners(sensor_setup, "sensor", hass, entry)
    names = lambda: {_name(e) for e in added if getattr(e, "_service_id", None) == "svc-timer"}  # noqa: E731
    assert "Time Remaining" in names() and "Time Elapsed" not in names()

    store_of(hass)[DISHWASHER_ID]["snapshot"]["services"]["svc-timer"]["secondsElapsed"] = 300
    listeners[f"smarthq_device_updated_{DISHWASHER_ID}"]()
    assert "Time Elapsed" in names()
    listeners[f"smarthq_device_updated_{DISHWASHER_ID}"]()  # not twice
    assert sum(1 for e in added if _name(e) == "Time Elapsed") == 1


def test_custom_cycle_disabled_appears_only_once_reported():
    from custom_components.smarthq.service_registry import (
        CMD_DISHWASHER_CUSTOM_CYCLE_SET,
        DISHWASHER_CUSTOM_CYCLE_SERVICE,
    )

    custom = service("svc-custom", DISHWASHER_CUSTOM_CYCLE_SERVICE, "cloud.smarthq.domain.dish.custom.cycle",
                     DISHWASHER, cmds=[CMD_DISHWASHER_CUSTOM_CYCLE_SET], state={"mode": CYCLE + "rinse"})
    hass, entry = make_hass({DISHWASHER_ID: [custom]}, names={DISHWASHER_ID: "Dishwasher"})
    added, listeners = _setup_capturing_listeners(binary_sensor_setup, "binary_sensor", hass, entry)
    assert "Custom Cycle Disabled" not in {_name(e) for e in added}
    store_of(hass)[DISHWASHER_ID]["snapshot"]["services"]["svc-custom"]["disabled"] = True
    listeners[f"smarthq_device_updated_{DISHWASHER_ID}"]()
    assert "Custom Cycle Disabled" in {_name(e) for e in added}


def test_appliance_firmware_is_the_device_software_version():
    from custom_components.smarthq.event import SmartHQAlertEvent
    from custom_components.smarthq.service_registry import FIRMWARE_SERVICE

    def firmware(sid, sdev, version):
        return service(sid, FIRMWARE_SERVICE, "cloud.smarthq.domain.firmware", sdev,
                       state={"versionCurrent": version, "upgradeStatus": "cloud.smarthq.type.upgrade.idle"})

    hass, entry = make_hass({
        FRIDGE_ID: [firmware("svc-fw", "cloud.smarthq.device.appliance", "45.0.13.177"),
                    firmware("svc-wifi", "cloud.smarthq.device.wifi", "0.005.15.174")],
        RANGE_ID: [firmware("svc-fw", "cloud.smarthq.device.appliance", "0.0.0.0")],
    })
    assert SmartHQAlertEvent(hass, entry, FRIDGE_ID, []).device_info["sw_version"] == "45.0.13.177"
    assert "sw_version" not in SmartHQAlertEvent(hass, entry, RANGE_ID, []).device_info


def test_a_refused_dishwasher_start_is_reported():
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.smarthq.button import async_setup_entry as button_setup
    from .appliance_fixtures import dishwasher_state

    hass, entry = make_hass({DISHWASHER_ID: [dishwasher_state()]}, names={DISHWASHER_ID: "Dishwasher"})
    client = hass.data[DOMAIN][ENTRY_ID]["client"]
    client.async_dishwasher_state_command = AsyncMock(side_effect=RuntimeError("remote start is off"))
    start = _by_name(run_platform(button_setup, hass, entry), DISHWASHER_ID)["Start Cycle"]
    with pytest.raises(HomeAssistantError, match="Start Cycle failed: remote start is off"):
        asyncio.run(start.async_press())


def test_every_platform_describes_the_appliance_alike():
    """The device registry keeps what an entity registered last: all must agree,
    and none may send an empty firmware."""
    import importlib

    from custom_components.smarthq.service_registry import FIRMWARE_SERVICE

    firmware = service("svc-fw", FIRMWARE_SERVICE, "cloud.smarthq.domain.firmware", "cloud.smarthq.device.appliance",
                       state={"versionCurrent": "45.0.16.214"})
    hass, entry = make_hass({DISHWASHER_ID: [firmware], RANGE_ID: []},
                            names={DISHWASHER_ID: "Dishwasher", RANGE_ID: "Oven"})
    builders = [importlib.import_module(f"custom_components.smarthq.{m}")._device_info_for
                for m in ("binary_sensor", "button", "climate", "select", "sensor", "switch", "text", "water_heater")]
    for device_id, expected_firmware in ((DISHWASHER_ID, "45.0.16.214"), (RANGE_ID, None)):
        infos = [build(hass, entry, device_id) for build in builders]
        assert all(info == infos[0] for info in infos), device_id
        assert infos[0].get("sw_version") == expected_firmware
        assert infos[0]["manufacturer"] == "GE Appliances"


def test_firmware_updates_are_shown_read_only():
    from homeassistant.components.update import UpdateEntityFeature

    from custom_components.smarthq.service_registry import FIRMWARE_SERVICE
    from custom_components.smarthq.update import async_setup_entry as update_setup

    def firmware(sid, part, **state):
        return service(sid, FIRMWARE_SERVICE, "cloud.smarthq.domain.firmware", f"cloud.smarthq.device.{part}",
                       cmds=["cloud.smarthq.command.firmware.v1.upgrade"], state=state)

    idle = "cloud.smarthq.type.upgrade.idle"
    hass, entry = make_hass({  # as a PDT755 and a PVD28 reported them
        DISHWASHER_ID: [
            firmware("svc-wifi", "wifi", versionCurrent="0.003.15.1", versionAvailable="0.005.15.174",
                     upgradeStatus="cloud.smarthq.type.upgrade.available", disabled=False),
            firmware("svc-fw", "appliance", versionCurrent="0.0.0.0", upgradeStatus=idle, disabled=True),
        ],
        FRIDGE_ID: [firmware("svc-fw", "appliance", versionCurrent="45.0.13.177", upgradeStatus=idle, disabled=True)],
    })
    updates = {(e._device_id, e._attr_name): e for e in run_platform(update_setup, hass, entry)}
    assert set(updates) == {(DISHWASHER_ID, "Wi-Fi Firmware"), (FRIDGE_ID, "Firmware")}  # no 0.0.0.0

    wifi = updates[(DISHWASHER_ID, "Wi-Fi Firmware")]
    assert (wifi.installed_version, wifi.latest_version) == ("0.003.15.1", "0.005.15.174")
    assert wifi.release_summary.startswith("Install it") and not wifi.in_progress
    assert not wifi.supported_features & UpdateEntityFeature.INSTALL  # read-only

    fridge = updates[(FRIDGE_ID, "Firmware")]
    assert fridge.installed_version == fridge.latest_version == "45.0.13.177"
    assert fridge.release_summary is None


def test_disabled_flags_are_diagnostic_not_problems():
    """A service's "disabled" flag means it takes no remote command now: no fault."""
    from homeassistant.components.binary_sensor import BinarySensorDeviceClass

    from custom_components.smarthq.binary_sensor import _STANDARD_BINARY_SPECS
    from custom_components.smarthq.service_registry import DISH_CONFIG_V1_SERVICE

    flags = [f for specs in _STANDARD_BINARY_SPECS.values() for f in specs if f.key == "disabled"]
    assert len(flags) == 7
    assert all(f.dev_cls is None and f.cat == EntityCategory.DIAGNOSTIC for f in flags)
    faults = [f for specs in _STANDARD_BINARY_SPECS.values() for f in specs if "FaultActive" in f.key]
    assert faults and all(f.dev_cls == BinarySensorDeviceClass.PROBLEM for f in faults)

    config = service("svc-dish-config", DISH_CONFIG_V1_SERVICE, "cloud.smarthq.domain.cycle.options",
                     DISHWASHER, state={"disabled": True}, config={"cycleOptions": []})
    hass, entry = make_hass({DISHWASHER_ID: [config]}, names={DISHWASHER_ID: "Dishwasher"})
    sensor = _by_name(run_platform(binary_sensor_setup, hass, entry), DISHWASHER_ID)["Dish Config Disabled"]
    assert sensor.is_on is True
    assert sensor.device_class is None
    assert sensor.entity_category == EntityCategory.DIAGNOSTIC
