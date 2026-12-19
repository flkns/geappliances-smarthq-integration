"""A Wi-Fi dishwasher: cycle select, cycle buttons, cycle alerts and the cycle end time."""

from datetime import timedelta
from unittest.mock import MagicMock, patch

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.util import dt as dt_util

from custom_components.smarthq.binary_sensor import (
    SmartHQAlertBinarySensor,
    async_setup_entry as binary_sensor_setup,
)
from custom_components.smarthq.button import async_setup_entry as button_setup
from custom_components.smarthq.select import (
    SmartHQDishwasherModeSelect,
    async_setup_entry as select_setup,
)
from custom_components.smarthq.sensor import SmartHQCycleEndSensor, async_setup_entry as sensor_setup
from custom_components.smarthq.service_registry import (
    CYCLETIMER_SERVICE,
    END_OF_CYCLE_ALERT,
    PAUSED_CYCLE_ALERT,
    alerts_ended_by,
)
from custom_components.smarthq.ws_client import SmartHQWebsocket

from .appliance_fixtures import (
    DISHWASHER,
    DISHWASHER_ID,
    FRIDGE_ID,
    dishwasher_cycle,
    dishwasher_state,
    fridge_door,
    make_hass,
    run_platform,
    service,
    store_of,
    temperature_units,
)

RUNNING = "cloud.smarthq.type.runstatus.running"
CYCLE_ACTIVE = "cloud.smarthq.type.dishwasher.cycle.indication.cycle.active"


def _dishwasher(*extra, state=None) -> tuple:
    services = [
        # Temperature units first: its mode must not be read as the cycle.
        temperature_units(),
        state or dishwasher_state(),
        dishwasher_cycle("normal"),
        dishwasher_cycle("heavy"),
        *extra,
    ]
    return make_hass({DISHWASHER_ID: services}, names={DISHWASHER_ID: "Dishwasher"})


def _cycle_select(hass, entry) -> SmartHQDishwasherModeSelect:
    (select,) = [e for e in run_platform(select_setup, hass, entry) if isinstance(e, SmartHQDishwasherModeSelect)]
    return select


def test_cycle_select_reads_the_dishwasher_state():
    hass, entry = _dishwasher(state=dishwasher_state(mode="cloud.smarthq.domain.dishwasher.mode.heavy"))
    select = _cycle_select(hass, entry)
    assert select._attr_name == "Cycle"
    assert select.options == ["Heavy", "Normal"]
    assert select.current_option == "Heavy"


def test_cycle_select_follows_live_disabled_flags():
    """Available unless every cycle is disabled, read from live state rather than the setup snapshot."""
    hass, entry = _dishwasher()
    select = _cycle_select(hass, entry)
    assert select.available is True
    services = store_of(hass)[DISHWASHER_ID]["snapshot"]["services"]
    services["svc-cycle-normal"]["disabled"] = True
    assert select.available is True
    services["svc-cycle-heavy"]["disabled"] = True
    assert select.available is False


def test_cycle_buttons_are_named_without_the_device_name():
    hass, entry = _dishwasher()
    names = sorted(e._attr_name for e in run_platform(button_setup, hass, entry))
    assert names == ["Pause Cycle", "Start Cycle", "Stop Cycle"]


# --- cycle alerts (PR #84) ------------------------------------------------------------

def _alerts(hass, entry) -> dict:
    return {
        e._token: e for e in run_platform(binary_sensor_setup, hass, entry)
        if isinstance(e, SmartHQAlertBinarySensor)
    }


def test_cycle_alerts_exist_before_the_first_cycle():
    hass, entry = _dishwasher()
    alerts = _alerts(hass, entry)
    assert {PAUSED_CYCLE_ALERT, END_OF_CYCLE_ALERT} <= set(alerts)
    complete = alerts[END_OF_CYCLE_ALERT]
    assert complete._attr_name == "Cycle Complete"
    assert complete.device_class is None
    assert alerts[PAUSED_CYCLE_ALERT]._attr_name == "Alert: Paused Cycle"


def test_other_appliances_get_no_cycle_alerts():
    hass, entry = make_hass({FRIDGE_ID: [fridge_door()]})
    assert not {PAUSED_CYCLE_ALERT, END_OF_CYCLE_ALERT} & set(_alerts(hass, entry))


def test_idle_dishwasher_is_not_paused():
    hass, entry = _dishwasher()
    assert _alerts(hass, entry)[PAUSED_CYCLE_ALERT].is_on is False


def test_pause_is_unknown_while_running_without_an_alert():
    hass, entry = _dishwasher(state=dishwasher_state(run_status=RUNNING, cycle_indication=CYCLE_ACTIVE))
    assert _alerts(hass, entry)[PAUSED_CYCLE_ALERT].is_on is None


def test_received_pause_alert_is_on():
    hass, entry = _dishwasher(state=dishwasher_state(run_status=RUNNING, cycle_indication=CYCLE_ACTIVE))
    store_of(hass)[DISHWASHER_ID]["alerts"] = {PAUSED_CYCLE_ALERT: {"active": True}}
    assert _alerts(hass, entry)[PAUSED_CYCLE_ALERT].is_on is True


def test_idle_dishwasher_ends_the_pause():
    assert PAUSED_CYCLE_ALERT in alerts_ended_by(dishwasher_state()["state"] | {
        "serviceType": "cloud.smarthq.service.dishwasher.state.v1",
    })
    running = {"serviceType": "cloud.smarthq.service.dishwasher.state.v1", "runStatus": RUNNING,
               "cycleIndication": CYCLE_ACTIVE}
    assert alerts_ended_by(running) == set()
    # A washer going idle is not a dishwasher.
    assert alerts_ended_by({"serviceType": "cloud.smarthq.service.laundry.state.v1",
                            "runStatus": "cloud.smarthq.type.runstatus.off"}) == set()


async def test_state_update_clears_a_stale_pause():
    store = {DISHWASHER_ID: {"alerts": {PAUSED_CYCLE_ALERT: {"active": True}}, "snapshot": {"services": {}}}}
    websocket = SmartHQWebsocket(MagicMock(), api=MagicMock(), device_ids=[DISHWASHER_ID], store=store)
    payload = {
        "kind": "pubsub#service",
        "deviceId": DISHWASHER_ID,
        "serviceId": "svc-dw-state",
        "serviceType": "cloud.smarthq.service.dishwasher.state.v1",
        "domainType": "cloud.smarthq.domain.dishwasher",
        "state": {"runStatus": "cloud.smarthq.type.runstatus.off"},
    }
    with patch("custom_components.smarthq.ws_client.async_dispatcher_send"):
        await websocket._on_message(payload)
    assert store[DISHWASHER_ID]["alerts"][PAUSED_CYCLE_ALERT]["active"] is False


# --- when the cycle ends ------------------------------------------------------------

def _cycle_end(seconds_remaining, *, running=True, domain="cloud.smarthq.domain.cycle",
               **timer_state) -> SmartHQCycleEndSensor:
    timer = service("svc-timer", CYCLETIMER_SERVICE, domain, DISHWASHER,
                    state={"secondsRemaining": seconds_remaining, "secondsElapsed": 600, **timer_state})
    state = dishwasher_state(run_status=RUNNING, cycle_indication=CYCLE_ACTIVE) if running else dishwasher_state()
    hass, entry = _dishwasher(timer, state=state)
    (sensor,) = [e for e in run_platform(sensor_setup, hass, entry) if isinstance(e, SmartHQCycleEndSensor)]
    sensor.async_write_ha_state = MagicMock()
    return sensor


def test_cycle_end_is_now_plus_time_remaining():
    sensor = _cycle_end(1800)
    assert sensor.device_class == SensorDeviceClass.TIMESTAMP
    sensor._signal_update()
    expected = dt_util.utcnow() + timedelta(seconds=1800)
    assert abs((sensor.native_value - expected).total_seconds()) < 5


def test_cycle_end_holds_steady_while_counting_down():
    sensor = _cycle_end(1800)
    sensor._signal_update()
    first = sensor.native_value
    state = sensor._get_state()
    state["secondsRemaining"] = 1770  # 30 s of countdown, read a moment later
    with patch("custom_components.smarthq.sensor.dt_util.utcnow", return_value=dt_util.utcnow() + timedelta(seconds=30)):
        sensor._signal_update()
    assert sensor.native_value == first


def test_cycle_end_moves_when_the_estimate_changes():
    sensor = _cycle_end(1800)
    sensor._signal_update()
    first = sensor.native_value
    sensor._get_state()["secondsRemaining"] = 3600
    sensor._signal_update()
    assert (sensor.native_value - first).total_seconds() > 1700


def test_cycle_end_is_unknown_when_idle():
    sensor = _cycle_end(0)
    sensor._signal_update()
    assert sensor.native_value is None


def test_cycle_end_is_unknown_while_the_dishwasher_is_idle():
    """An idle dishwasher reports the length of the cycle it has selected."""
    sensor = _cycle_end(8640, running=False)
    sensor._signal_update()
    assert sensor.native_value is None


def test_cycle_end_is_unknown_while_offline():
    sensor = _cycle_end(1800)
    store_of(sensor.hass)[DISHWASHER_ID]["presence"] = {"presence": "OFFLINE"}
    sensor._signal_update()
    assert sensor.native_value is None


def test_cycle_end_is_unknown_while_paused():
    sensor = _cycle_end(1800, paused=True)
    sensor._signal_update()
    assert sensor.native_value is None


def test_delay_timer_is_named_for_the_delay_and_counts_while_waiting():
    sensor = _cycle_end(3600, running=False, domain="cloud.smarthq.domain.delay")
    assert sensor.entity_description.name == "Delay Ends"
    sensor._signal_update()
    expected = dt_util.utcnow() + timedelta(seconds=3600)
    assert abs((sensor.native_value - expected).total_seconds()) < 5
    hass, entry = _dishwasher(service("svc-delay", CYCLETIMER_SERVICE, "cloud.smarthq.domain.delay", DISHWASHER,
                                      state={"secondsRemaining": 0, "paused": False}))
    names = {e.entity_description.name for e in run_platform(sensor_setup, hass, entry)
             if getattr(e, "_service_id", None) == "svc-delay"}
    assert {"Delay Remaining", "Delay Ends"} <= names
    assert "Cycle End" not in names
