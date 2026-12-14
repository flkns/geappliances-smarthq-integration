"""Service lists for GE Profile appliances, and a harness that runs a platform on them.

The refrigerator follows what a PVD28 reports in the upstream issues: one door
service with a flag per door (#77), door alarms (#76) and a water meter
counting fluid ounces (#75). The dishwasher follows the dishwasher.state.v1
fields PR #84 reads. Service IDs are made up.
"""

import asyncio
from typing import Any, Callable, Dict, List
from unittest.mock import MagicMock, patch

from custom_components.smarthq.const import DOMAIN
from custom_components.smarthq.service_registry import (
    CMD_MODE_SET,
    CMD_TOGGLE_SET,
    DISHWASHER_STATE_V1_SERVICE,
    DOOR_SERVICE,
    INTEGER_SERVICE,
    MODE_SERVICE,
    TOGGLE_SERVICE,
)

ENTRY_ID = "test-entry"
FRIDGE_ID = "fridge-device"
DISHWASHER_ID = "dishwasher-device"
RANGE_ID = "range-device"

FRIDGE = "cloud.smarthq.device.refrigerator"
DISHWASHER = "cloud.smarthq.device.dishwasher"
DISHWASHER_MODE_V1 = "cloud.smarthq.service.dishwasher.mode.v1"
CMD_DISHWASHER_MODE_SET = "cloud.smarthq.command.dishwasher.mode.v1.set"

ALL_DOORS_CLOSED = {
    "topLeftOpen": False,
    "topRightOpen": False,
    "topRightDoorInDoorOpen": False,
    "middleOpen": False,
    "bottomOpen": False,
}


def service(service_id: str, stype: str, domain: str, sdev: str, *,
            cmds: List[str] | None = None, state: Dict[str, Any] | None = None,
            config: Dict[str, Any] | None = None) -> Dict[str, Any]:
    svc: Dict[str, Any] = {
        "serviceId": service_id,
        "serviceType": stype,
        "domainType": domain,
        "serviceDeviceType": sdev,
        "supportedCommands": cmds or [],
        "state": state or {},
    }
    if config is not None:
        svc["config"] = config
    return svc


def fridge_door(state: Dict[str, Any] | None = None) -> Dict[str, Any]:
    return service("svc-door", DOOR_SERVICE, "cloud.smarthq.domain.door", FRIDGE,
                   state=dict(ALL_DOORS_CLOSED if state is None else state))


def fridge_water_meter(fluid_ounces: int) -> Dict[str, Any]:
    return service(
        "svc-water", INTEGER_SERVICE, "cloud.smarthq.domain.water", "cloud.smarthq.device.meter",
        state={"value": fluid_ounces},
        config={"integerUnits": "cloud.smarthq.type.integerunits.ounces.fluid"},
    )


def fridge_toggle(service_id: str, domain: str, sdev: str = FRIDGE) -> Dict[str, Any]:
    return service(service_id, TOGGLE_SERVICE, domain, sdev, cmds=[CMD_TOGGLE_SET], state={"on": False})


def temperature_units(mode: str = "cloud.smarthq.type.mode.fahrenheit") -> Dict[str, Any]:
    return service(
        "svc-units", MODE_SERVICE, "cloud.smarthq.domain.temperatureunits", "cloud.smarthq.device.appliance",
        cmds=[CMD_MODE_SET], state={"mode": mode},
        config={"supportedModes": ["cloud.smarthq.type.mode.fahrenheit", "cloud.smarthq.type.mode.celsius"]},
    )


def dishwasher_state(run_status: str = "cloud.smarthq.type.runstatus.off",
                     mode: str = "cloud.smarthq.domain.dishwasher.mode.normal",
                     cycle_indication: str = "cloud.smarthq.type.dishwasher.cycle.indication.cycle.inactive",
                     ) -> Dict[str, Any]:
    return service(
        "svc-dw-state", DISHWASHER_STATE_V1_SERVICE, "cloud.smarthq.domain.dishwasher", DISHWASHER,
        cmds=[
            "cloud.smarthq.command.dishwasher.state.v1.start",
            "cloud.smarthq.command.dishwasher.state.v1.stop",
            "cloud.smarthq.command.dishwasher.state.v1.pause",
        ],
        state={"runStatus": run_status, "mode": mode, "cycleIndication": cycle_indication},
    )


def dishwasher_cycle(name: str, disabled: bool = False) -> Dict[str, Any]:
    return service(
        f"svc-cycle-{name}", DISHWASHER_MODE_V1, f"cloud.smarthq.domain.dishwasher.mode.{name}", DISHWASHER,
        cmds=[CMD_DISHWASHER_MODE_SET], state={"disabled": disabled},
    )


def make_hass(devices: Dict[str, List[Dict[str, Any]]], names: Dict[str, str] | None = None,
              settings: Dict[str, List[Dict[str, Any]]] | None = None) -> tuple[MagicMock, MagicMock]:
    """hass and entry with coordinator data and a store seeded as __init__ seeds it."""
    names = names or {}
    settings = settings or {}
    coordinator = MagicMock()
    coordinator.data = {}
    store: Dict[str, Any] = {}
    for device_id, services in devices.items():
        info = {"nickname": names.get(device_id, "Appliance"), "model": "TEST"}
        coordinator.data[device_id] = {
            "info": info,
            "item": {"services": services},
            "settings": settings.get(device_id, []),
        }
        snapshot_services = {}
        for svc in services:
            state = dict(svc.get("state") or {})
            state.update(
                serviceType=svc["serviceType"],
                domainType=svc["domainType"],
                serviceDeviceType=svc["serviceDeviceType"],
            )
            if "config" in svc:
                state["config"] = svc["config"]
            snapshot_services[svc["serviceId"]] = state
        store[device_id] = {
            "info": info,
            "presence": {"presence": "ONLINE"},
            "settings": settings.get(device_id, []),
            "snapshot": {"services": snapshot_services, "index": {}},
        }
    hass = MagicMock()
    hass.data = {DOMAIN: {ENTRY_ID: {
        "client": MagicMock(), "api": MagicMock(), "coordinator": coordinator, "store": store,
    }}}
    entry = MagicMock()
    entry.entry_id = ENTRY_ID
    entry.options = {}
    return hass, entry


def run_platform(setup: Callable, hass: MagicMock, entry: MagicMock) -> list:
    """Run a platform's async_setup_entry; return every entity it added."""
    added: list = []
    with patch("custom_components.smarthq.binary_sensor.er") as registry:
        registry.async_entries_for_config_entry.return_value = []
        asyncio.run(setup(hass, entry, lambda entities, **kwargs: added.extend(entities)))
    return added


def store_of(hass: MagicMock) -> Dict[str, Any]:
    return hass.data[DOMAIN][ENTRY_ID]["store"]
