"""A 4-door refrigerator with Door-in-Door (PVD28 family): doors, door alarms, water meter, lights."""

from unittest.mock import MagicMock, patch

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import PERCENTAGE, UnitOfVolume

from custom_components.smarthq.binary_sensor import (
    SmartHQAlertBinarySensor,
    SmartHQDoorBinarySensor,
    SmartHQDoorFlagBinarySensor,
    _alert_name,
    async_setup_entry as binary_sensor_setup,
)
from custom_components.smarthq.sensor import (
    SmartHQWaterMeterSensor,
    _integer_units_to_ha,
    async_setup_entry as sensor_setup,
)
from custom_components.smarthq.service_registry import INTEGER_SERVICE, alerts_ended_by
from custom_components.smarthq.switch import async_setup_entry as switch_setup
from custom_components.smarthq.ws_client import SmartHQWebsocket

from .appliance_fixtures import (
    ALL_DOORS_CLOSED,
    FRIDGE,
    FRIDGE_ID,
    fridge_door,
    fridge_toggle,
    fridge_water_meter,
    make_hass,
    run_platform,
    service,
    store_of,
)

FREEZER_DOOR_OPEN = "cloud.smarthq.alert.door.open.freezer"
FREEZER_DOOR_ALARM = "cloud.smarthq.alert.door.alarm.freezer"
LEFT_DOOR_ALARM = "cloud.smarthq.alert.left.door.alarm.freshfood"
DOOR_IN_DOOR_ALARM = "cloud.smarthq.alert.right.doorindoor.alarm.freshfood"


def _door_sensors(state: dict | None = None) -> list:
    hass, entry = make_hass({FRIDGE_ID: [fridge_door(state)]}, names={FRIDGE_ID: "Refrigerator"})
    return [e for e in run_platform(binary_sensor_setup, hass, entry)
            if isinstance(e, (SmartHQDoorBinarySensor, SmartHQDoorFlagBinarySensor))]


def test_each_door_gets_its_own_sensor():
    """Five doors, five sensors, plus the one that is on while any door is open."""
    sensors = _door_sensors()
    names = sorted(e._attr_name for e in sensors)
    assert names == sorted([
        "Door", "Fresh Food Left Door", "Fresh Food Right Door", "Door-in-Door",
        "Convertible Drawer", "Freezer Door",
    ])
    assert all(e.device_class == BinarySensorDeviceClass.DOOR for e in sensors)
    assert all(e.has_entity_name for e in sensors)


def test_door_sensor_follows_its_own_flag():
    state = dict(ALL_DOORS_CLOSED, bottomOpen=True)
    sensors = {e._attr_name: e for e in _door_sensors(state)}
    assert sensors["Freezer Door"].is_on is True
    assert sensors["Fresh Food Left Door"].is_on is False
    assert sensors["Door"].is_on is True


def test_door_unique_ids_are_per_flag():
    uids = {e.unique_id for e in _door_sensors() if isinstance(e, SmartHQDoorFlagBinarySensor)}
    assert f"{FRIDGE_ID}_svc-door_door_bottomOpen" in uids
    assert len(uids) == 5


def test_single_door_service_gets_no_extra_sensor():
    """A service with one flag already is that door: no duplicate."""
    sensors = _door_sensors({"doorOpen": False})
    assert [e._attr_name for e in sensors] == ["Door"]


def test_doors_reported_later_are_added():
    """A door service with no flags at setup gets its door sensors once they arrive."""
    hass, entry = make_hass({FRIDGE_ID: [fridge_door({})]}, names={FRIDGE_ID: "Refrigerator"})
    added: list = []
    listeners = {}

    def connect(_hass, signal, target):
        listeners[signal] = target
        return lambda: None

    import asyncio
    with patch("custom_components.smarthq.binary_sensor.er") as registry, \
            patch("custom_components.smarthq.binary_sensor.async_dispatcher_connect", side_effect=connect):
        registry.async_entries_for_config_entry.return_value = []
        asyncio.run(binary_sensor_setup(hass, entry, lambda entities, **kwargs: added.extend(entities)))
        assert not [e for e in added if isinstance(e, SmartHQDoorFlagBinarySensor)]

        store_of(hass)[FRIDGE_ID]["snapshot"]["services"]["svc-door"].update(ALL_DOORS_CLOSED)
        for target in listeners.values():
            target()
        for target in listeners.values():
            target()  # a second update adds nothing new

    assert len([e for e in added if isinstance(e, SmartHQDoorFlagBinarySensor)]) == 5


def test_door_alert_names_are_readable():
    assert _alert_name(DOOR_IN_DOOR_ALARM) == "Door-in-Door Alarm"
    assert _alert_name("cloud.smarthq.alert.door.alarm.convertiblecompartment") == "Convertible Drawer Door Alarm"
    assert _alert_name("cloud.smarthq.alert.icemaker.full.freshfood") == "Fresh Food Ice Maker Full"


def test_alert_sensors_carry_the_device_name():
    hass, entry = make_hass({FRIDGE_ID: []})
    alert = SmartHQAlertBinarySensor(hass, entry, FRIDGE_ID, FREEZER_DOOR_ALARM)
    assert alert.has_entity_name is True
    assert alert._attr_name == "Alert: Freezer Door Alarm"


# --- door alarms end when the door closes (#76) -----------------------------------

def test_closed_door_ends_its_alarms():
    assert alerts_ended_by({"bottomOpen": False}) == {FREEZER_DOOR_OPEN, FREEZER_DOOR_ALARM}
    assert alerts_ended_by({"topRightDoorInDoorOpen": False}) == {DOOR_IN_DOOR_ALARM}


def test_open_or_unreported_door_ends_nothing():
    assert alerts_ended_by({"bottomOpen": True}) == set()
    assert alerts_ended_by({}) == set()
    assert alerts_ended_by({"bottomOpen": None}) == set()


async def _door_update(state: dict, alerts: dict) -> tuple[dict, MagicMock]:
    store = {FRIDGE_ID: {"alerts": alerts, "snapshot": {"services": {}}}}
    hass = MagicMock()
    websocket = SmartHQWebsocket(hass, api=MagicMock(), device_ids=[FRIDGE_ID], store=store)
    payload = {
        "kind": "pubsub#service",
        "deviceId": FRIDGE_ID,
        "serviceId": "svc-door",
        "serviceType": "cloud.smarthq.service.door",
        "domainType": "cloud.smarthq.domain.door",
        "state": state,
    }
    with patch("custom_components.smarthq.ws_client.async_dispatcher_send"):
        await websocket._on_message(payload)
    return store[FRIDGE_ID]["alerts"], hass


async def test_door_update_clears_the_active_alarm_once():
    alerts, hass = await _door_update(
        dict(ALL_DOORS_CLOSED, topLeftOpen=True),
        {FREEZER_DOOR_ALARM: {"active": True}, LEFT_DOOR_ALARM: {"active": True}},
    )
    assert alerts[FREEZER_DOOR_ALARM]["active"] is False
    assert alerts[FREEZER_DOOR_ALARM]["cleared_by"] == "state"
    assert alerts[LEFT_DOOR_ALARM]["active"] is True  # that door is still open
    fired = [c.args for c in hass.bus.async_fire.call_args_list]
    assert fired == [("smarthq_alert", {
        "device_id": FRIDGE_ID, "alert_type": FREEZER_DOOR_ALARM, "active": False,
        "data": {"cleared_by": "state"},
    })]


async def test_door_update_leaves_cleared_alarm_alone():
    alerts, hass = await _door_update(ALL_DOORS_CLOSED, {FREEZER_DOOR_ALARM: {"active": False}})
    assert alerts[FREEZER_DOOR_ALARM] == {"active": False}
    hass.bus.async_fire.assert_not_called()


async def test_alert_records_its_time():
    store = {FRIDGE_ID: {}}
    websocket = SmartHQWebsocket(MagicMock(), api=MagicMock(), device_ids=[FRIDGE_ID], store=store)
    payload = {
        "kind": "pubsub#alert",
        "deviceId": FRIDGE_ID,
        "alertType": FREEZER_DOOR_ALARM,
        "lastAlertTime": "2026-11-05T03:30:37.572Z",
        "services": [],
    }
    with patch("custom_components.smarthq.ws_client.async_dispatcher_send"):
        await websocket._on_message(payload)
    assert store[FRIDGE_ID]["alerts"][FREEZER_DOOR_ALARM]["last_ts"] == "2026-11-05T03:30:37.572Z"


# --- water meter (#75) ------------------------------------------------------------

def _sensors(*services) -> list:
    hass, entry = make_hass({FRIDGE_ID: list(services)}, names={FRIDGE_ID: "Refrigerator"})
    return run_platform(sensor_setup, hass, entry)


def test_water_meter_reports_gallons():
    meters = [e for e in _sensors(fridge_water_meter(256)) if isinstance(e, SmartHQWaterMeterSensor)]
    assert len(meters) == 1
    meter = meters[0]
    assert meter.native_value == 2.0
    assert meter.native_unit_of_measurement == UnitOfVolume.GALLONS
    assert meter.device_class == SensorDeviceClass.WATER
    assert meter.state_class == SensorStateClass.TOTAL_INCREASING
    assert meter.unique_id == f"{FRIDGE_ID}_svc-water_integer"


def test_fluid_ounces_off_a_meter_are_a_volume():
    assert _integer_units_to_ha("cloud.smarthq.type.integerunits.ounces.fluid") == (
        UnitOfVolume.FLUID_OUNCES, SensorDeviceClass.VOLUME,
    )


def test_percentage_is_a_battery_only_on_a_battery_domain():
    units = "cloud.smarthq.type.integerunits.percentage"
    assert _integer_units_to_ha(units, "cloud.smarthq.domain.filter.life") == (PERCENTAGE, None)
    assert _integer_units_to_ha(units, "cloud.smarthq.domain.battery") == (PERCENTAGE, SensorDeviceClass.BATTERY)


def test_filter_life_percentage_is_not_a_battery():
    filter_life = service(
        "svc-filter", INTEGER_SERVICE, "cloud.smarthq.domain.filter.life", f"{FRIDGE}.waterfilter",
        state={"value": 80}, config={"integerUnits": "cloud.smarthq.type.integerunits.percentage"},
    )
    (sensor,) = [e for e in _sensors(filter_life) if e.unique_id.endswith("svc-filter_integer")]
    assert sensor.device_class is None
    assert sensor.native_unit_of_measurement == PERCENTAGE


# --- lights are not "Cavity Light" on a refrigerator -------------------------------

def _switch_names(*services) -> list[str]:
    hass, entry = make_hass({FRIDGE_ID: list(services)}, names={FRIDGE_ID: "Refrigerator"})
    return sorted(e._attr_name for e in run_platform(switch_setup, hass, entry))


def test_refrigerator_lights_are_named_for_what_they_light():
    names = _switch_names(
        fridge_toggle("svc-light", "cloud.smarthq.domain.light"),
        fridge_toggle("svc-dispenser-light", "cloud.smarthq.domain.light", f"{FRIDGE}.dispenserlight"),
    )
    assert names == ["Dispenser Light", "Light"]


def test_oven_light_is_still_the_cavity_light():
    names = _switch_names(fridge_toggle("svc-oven-light", "cloud.smarthq.domain.light", "cloud.smarthq.device.oven"))
    assert names == ["Cavity Light"]
