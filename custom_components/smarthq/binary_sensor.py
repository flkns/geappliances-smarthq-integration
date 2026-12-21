from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Optional

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorDeviceClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.entity import EntityCategory

from .device import appliance_device_info
from .const import DOMAIN, sdev_prefix
from .dispatcher import SIGNAL_DEVICE_UPDATED
from .sensor import _camel_to_words
from .service_registry import (
    FIRMWARE_SERVICE,
    DOOR_SERVICE,
    FILTER_SERVICE,
    CONNECT_SERVICE,
    TOGGLE_SERVICE,
    CMD_TOGGLE_SET,
    FILTER_STATUS_DOMAIN,
    DOOR_DOMAIN,
    FULL_DOMAIN,
    STOPWATCH_SERVICE,
    ENHANCEDFEATURE_SERVICE,
    DISHWASHER_STATE_SERVICE,
    DISHWASHER_STATE_V1_SERVICE,
    DRYER_RACK_SERVICE,
    DESCALE_V1_SERVICE,
    FLEXDISPENSE_SERVICE,
    COOKING_OVEN_PROBE_TEMP_SERVICE,
    COOKING_ADVANTIUM_SERVICE,
    PIZZAOVEN_STATE_SERVICE,
    PIZZAOVEN_REMINDERS_SERVICE,
    DISH_CONFIG_V1_SERVICE,
    DEMANDRESPONSE_EVENT_V1_SERVICE,
    LAUNDRY_PRICEMENU_V1_SERVICE,
    REMOTECYCLESELECTION_SERVICE,
    DISHDRAWER_MODE_LEGACY_SERVICE,
    DISHDRAWER_STATE_LEGACY_SERVICE,
    DISHWASHER_STATE_LEGACY_SERVICE,
    DISHWASHER_CUSTOM_CYCLE_SERVICE,
    COFFEEBREWER_V2_SERVICE,
    COMMON_ALERTS,
    ALERT_PREFIX,
    DISHWASHER_CYCLE_ALERTS,
    END_OF_CYCLE_ALERT,
    PAUSED_CYCLE_ALERT,
    dishwasher_is_idle,
    make_unique_id,
    get_service_mapping,
    is_platform_mapped,
)

_LOGGER = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data-driven standard binary sensor specs
# ---------------------------------------------------------------------------
# _BF: one entry per (state_key, uid_suffix) for SmartHQDishwasherFaultBinarySensor.
# cls values:
#   "F"  → SmartHQDishwasherFaultBinarySensor(label, key, dev_cls, uid)
#   "R"  → SmartHQReminderBinarySensor(label, key, uid)
#   "CB" → SmartHQCoffeeBrewerStatusBinarySensor(label, key, dev_cls, uid)
from dataclasses import dataclass, field as dc_field

@dataclass
class _BF:
    key: str
    uid: str
    label: str
    dev_cls: Optional[BinarySensorDeviceClass]
    cls: str = "F"   # "F", "R", "CB"
    optional: bool = False  # only when the service reports the key
    cat: Optional[EntityCategory] = None  # entity_category


# A service's "disabled" flag means it takes no remote command right now, which
# is not a fault: those sensors are diagnostic, without the problem class.
_STANDARD_BINARY_SPECS: dict[str, list[_BF]] = {
    DRYER_RACK_SERVICE: [
        _BF("on",     "dryer_rack_on",  "Rack Dry",      BinarySensorDeviceClass.RUNNING),
    ],
    DESCALE_V1_SERVICE: [
        _BF("needed", "descale_needed", "Descale Needed", BinarySensorDeviceClass.PROBLEM),
    ],
    DISHWASHER_STATE_SERVICE: [
        _BF("criticalFaultActive",    "dw_critical_fault",    "Critical Fault",     BinarySensorDeviceClass.PROBLEM),
        _BF("nonCriticalFaultActive", "dw_noncritical_fault", "Non-Critical Fault", BinarySensorDeviceClass.PROBLEM),
    ],
    # Whether the dishwasher can be started remotely (Remote Start pressed
    # on the panel, door closed). Its cycle options are selects and switches.
    DISHWASHER_STATE_V1_SERVICE: [
        _BF("remoteEnable",   "dw_remote_enable",   "Remote Start",    None, optional=True),
        _BF("canStart",       "dw_can_start",       "Ready to Start",  None, optional=True),
    ],
    COOKING_OVEN_PROBE_TEMP_SERVICE: [
        _BF("probePresentUpperOven", "probe_upper_present", "Upper Probe Present", BinarySensorDeviceClass.CONNECTIVITY),
        _BF("probePresentLowerOven", "probe_lower_present", "Lower Probe Present", BinarySensorDeviceClass.CONNECTIVITY),
    ],
    COOKING_ADVANTIUM_SERVICE: [
        _BF("doorClosed",       "adv_door",         "Door",               BinarySensorDeviceClass.DOOR),
        _BF("coolingFanActive", "adv_cooling_fan",  "Cooling Fan Active", BinarySensorDeviceClass.RUNNING),
        _BF("sensingActive",    "adv_sensing",      "Sensing Active",     BinarySensorDeviceClass.RUNNING),
    ],
    PIZZAOVEN_STATE_SERVICE: [
        _BF("domeState", "pzo_dome_open", "Dome Open", BinarySensorDeviceClass.OPENING),
    ],
    PIZZAOVEN_REMINDERS_SERVICE: [
        _BF("pizzaRotateReminder",     "pzo_rem_rotate", "Rotate Reminder",      None, "R"),
        _BF("pizzaFinalCheckReminder", "pzo_rem_final",  "Final Check Reminder", None, "R"),
        _BF("pizzaDoneReminder",       "pzo_rem_done",   "Done Reminder",        None, "R"),
    ],
    DISH_CONFIG_V1_SERVICE: [
        _BF("disabled", "dish_cfg_disabled", "Dish Config Disabled", None, cat=EntityCategory.DIAGNOSTIC),
    ],
    DEMANDRESPONSE_EVENT_V1_SERVICE: [
        _BF("disabled", "dr_event_disabled", "Demand Response Event Disabled", None, cat=EntityCategory.DIAGNOSTIC),
    ],
    LAUNDRY_PRICEMENU_V1_SERVICE: [
        _BF("disabled", "pricemenu_disabled", "Laundry Price Menu Disabled", None, cat=EntityCategory.DIAGNOSTIC),
    ],
    REMOTECYCLESELECTION_SERVICE: [
        _BF("disabled", "rcs_disabled", "Remote Cycle Selection Disabled", None, cat=EntityCategory.DIAGNOSTIC),
    ],
    DISHDRAWER_STATE_LEGACY_SERVICE: [
        _BF("canStart",     "ddr_can_start",     "Dishdrawer Can Start",    BinarySensorDeviceClass.RUNNING),
        _BF("remoteEnable", "ddr_remote_enable", "Dishdrawer Remote Enable",BinarySensorDeviceClass.CONNECTIVITY),
        _BF("disabled",     "ddr_disabled",      "Dishdrawer Disabled",     None, cat=EntityCategory.DIAGNOSTIC),
    ],
    DISHWASHER_STATE_LEGACY_SERVICE: [
        _BF("disabled",   "dws_lg_disabled",    "Dishwasher Disabled",    None, cat=EntityCategory.DIAGNOSTIC),
        _BF("bottleWash", "dws_lg_bottle_wash", "Dishwasher Bottle Wash", BinarySensorDeviceClass.RUNNING),
        _BF("steam",      "dws_lg_steam",       "Dishwasher Steam",       BinarySensorDeviceClass.RUNNING),
    ],
    DISHWASHER_CUSTOM_CYCLE_SERVICE: [
        _BF("disabled", "dw_custom_cycle_disabled", "Custom Cycle Disabled", None, cat=EntityCategory.DIAGNOSTIC,
            optional=True),
    ],
    COFFEEBREWER_V2_SERVICE: [
        _BF("potPresent",      "coffee_pot_present",  "Pot Present",       BinarySensorDeviceClass.CONNECTIVITY, "CB"),
        _BF("outOfWater",      "coffee_out_water",    "Out of Water",      BinarySensorDeviceClass.PROBLEM,      "CB"),
        _BF("outOfBeans",      "coffee_out_beans",    "Out of Beans",      BinarySensorDeviceClass.PROBLEM,      "CB"),
        _BF("cleanBrewBasket", "coffee_clean_basket", "Clean Brew Basket", BinarySensorDeviceClass.PROBLEM,      "CB"),
    ],
}


def _build_standard_binary_sensors(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device_id: str,
    service_id: str,
    stype: str,
    created: set[str],
) -> list[BinarySensorEntity]:
    """Create binary sensor entities for a standard (data-driven) serviceType."""
    result: list[BinarySensorEntity] = []
    snapshot = (_store(hass, entry).get(device_id) or {}).get("snapshot") or {}
    state = (snapshot.get("services") or {}).get(service_id) or {}
    for f in _STANDARD_BINARY_SPECS.get(stype, []):
        uid = make_unique_id(device_id, service_id, f.uid)
        if uid in created:
            continue
        if f.optional and f.key not in state:
            continue
        created.add(uid)
        if f.cls == "R":
            result.append(SmartHQReminderBinarySensor(
                hass, entry, device_id, service_id, f.label, f.key, uid,
            ))
        elif f.cls == "CB":
            result.append(SmartHQCoffeeBrewerStatusBinarySensor(
                hass, entry, device_id, service_id, f.label, f.key, f.dev_cls, uid,
            ))
        else:  # "F"
            entity = SmartHQDishwasherFaultBinarySensor(
                hass, entry, device_id, service_id, f.label, f.key, f.dev_cls, uid,
            )
            if f.cat is not None:
                entity._attr_entity_category = f.cat
            result.append(entity)
    return result


def _bucket(hass: HomeAssistant, entry: ConfigEntry) -> Dict[str, Any]:
    return hass.data.get(DOMAIN, {}).get(entry.entry_id) or {}


def _store(hass: HomeAssistant, entry: ConfigEntry) -> Dict[str, Any]:
    return _bucket(hass, entry).get("store") or {}


def _known_devices(hass: HomeAssistant, entry: ConfigEntry) -> List[str]:
    return list(_store(hass, entry).keys())


def _iter_alert_tokens(hass: HomeAssistant, entry: ConfigEntry, did: str) -> Iterable[str]:
    alerts = (_store(hass, entry).get(did) or {}).get("alerts") or {}
    for token in alerts.keys():
        if isinstance(token, str) and token.startswith("cloud.smarthq.alert."):
            yield token


def _dishwasher_states(hass: HomeAssistant, entry: ConfigEntry, did: str) -> List[Dict[str, Any]]:
    """Snapshot states of a device's dishwasher state services (empty for other appliances)."""
    snap = (_store(hass, entry).get(did) or {}).get("snapshot") or {}
    return [
        st for st in (snap.get("services") or {}).values()
        if isinstance(st, dict) and str(st.get("serviceType") or "").startswith(DISHWASHER_STATE_SERVICE)
    ]


def _registered_alert_tokens(hass: HomeAssistant, entry: ConfigEntry, did: str) -> Iterable[str]:
    """Alert tokens whose entities exist in the registry; the WS store is empty after a restart."""
    prefix = f"{DOMAIN}:{did}:alert:"
    registry = er.async_get(hass)
    for reg in er.async_entries_for_config_entry(registry, entry.entry_id):
        if reg.domain == "binary_sensor" and reg.unique_id.startswith(prefix):
            yield reg.unique_id[len(prefix):]


def _dev_payload(hass: HomeAssistant, entry: ConfigEntry, device_id: str) -> Dict[str, Any]:
    """Get device payload from store."""
    return _store(hass, entry).get(device_id) or {}


def _device_info_for(hass: HomeAssistant, entry: ConfigEntry, device_id: str) -> Dict[str, Any]:
    """The appliance's device; see device.py."""
    return appliance_device_info(hass, entry, device_id)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up SmartHQ binary sensors.

    Sources:
    1. COMMON_ALERTS (pre-registered) → SmartHQAlertBinarySensor (7 per device, always present)
    2. WS store dynamic alerts        → SmartHQAlertBinarySensor (device-specific, on receive)
    3. coordinator.data               → SmartHQFirmwareUpdateBinarySensor (firmware.v1)
                                      → SmartHQDoorBinarySensor (door)
                                      → SmartHQFilterBinarySensor (filter.v1)
    """
    store = _store(hass, entry)
    if not store:
        return

    created: set[str] = set()
    entities: List[BinarySensorEntity] = []

    # 1) Pre-register COMMON_ALERTS for every known device.
    #    This ensures all 7 common alert entities exist immediately after HA
    #    startup — before any WS alert message is received — so automations
    #    can reference them reliably.
    for did in _known_devices(hass, entry):
        tokens = list(COMMON_ALERTS)
        # A dishwasher's paused and complete alerts exist from the start, so
        # automations can use them before the first cycle ends.
        if _dishwasher_states(hass, entry, did):
            tokens.extend(DISHWASHER_CYCLE_ALERTS)
        for token in tokens:
            uid = f"{DOMAIN}:{did}:alert:{token}"
            if uid in created:
                continue
            created.add(uid)
            entities.append(SmartHQAlertBinarySensor(hass, entry, did, token))

    # A connection sensor per appliance: SmartHQ's presence, read again every
    # 10 minutes and after a websocket reconnect.
    for did, dev in store.items():
        uid = f"{DOMAIN}:{did}:connection"
        if isinstance(dev, dict) and uid not in created:
            created.add(uid)
            entities.append(SmartHQConnectionBinarySensor(hass, entry, did, uid))

    # 2) Also register any device-specific alerts already in the WS store
    #    (e.g. alerts received before this setup_entry call, or non-common ones)
    #    and those seen before a restart, which exist only in the entity registry.
    for did in _known_devices(hass, entry):
        for token in (*_iter_alert_tokens(hass, entry, did), *_registered_alert_tokens(hass, entry, did)):
            uid = f"{DOMAIN}:{did}:alert:{token}"
            if uid in created:
                continue
            created.add(uid)
            entities.append(SmartHQAlertBinarySensor(hass, entry, did, token))

    if entities:
        async_add_entities(entities, update_before_add=True)

    # 2) Coordinator-based sensors: firmware / door / filter
    bucket = hass.data.get(DOMAIN, {}).get(entry.entry_id) or {}
    coordinator = bucket.get("coordinator")
    # device_id -> door service ids, checked again on updates for doors that
    # report their flag only later
    door_services: Dict[str, List[str]] = {}
    # device_id -> (service_id, serviceType) of standard services with
    # optional fields, which get their sensor once the service reports them
    optional_services: Dict[str, List[tuple]] = {}
    if coordinator and coordinator.data:
        coord_entities: List[BinarySensorEntity] = []

        for device_id, device_item in coordinator.data.items():
            item = device_item.get("item") or {}
            services_list: list = item.get("services") or []
            if not isinstance(services_list, list):
                continue

            for svc in services_list:
                if not isinstance(svc, dict):
                    continue

                stype = svc.get("serviceType") or ""
                service_id = svc.get("id") or svc.get("serviceId") or ""
                cmds = svc.get("supportedCommands") or []

                # ── Allowlist check ──
                if get_service_mapping(stype) is None:
                    _LOGGER.debug("[BINARY_SENSOR] Skipping unmapped serviceType=%s", stype)
                    continue
                if not is_platform_mapped(stype, "binary_sensor"):
                    continue

                if stype == TOGGLE_SERVICE:
                    # Read-only toggle (no supportedCommands) on the filter-status
                    # domain: expose as a diagnostic problem binary_sensor instead
                    # of skipping it (switch.py only creates a switch when
                    # CMD_TOGGLE_SET is present, so this is mutually exclusive).
                    dom = svc.get("domainType") or ""
                    # Read-only toggle on the door domain: some appliances report
                    # door state this way rather than via DOOR_SERVICE (e.g. the
                    # Fisher & Paykel dishwasher publishes cloud.smarthq.domain.door
                    # as a toggle with no supportedCommands). Without this it is
                    # dropped by both platforms and the door state is never exposed.
                    if CMD_TOGGLE_SET not in cmds and dom == DOOR_DOMAIN:
                        uid = make_unique_id(device_id, service_id, "door")
                        if uid not in created:
                            created.add(uid)
                            coord_entities.append(
                                SmartHQDoorBinarySensor(hass, entry, device_id, service_id, "Door", uid)
                            )
                        continue
                    # Read-only toggle on an ice maker's "full" domain: the
                    # ice bucket is full (a refrigerator's icemaker.1).
                    if CMD_TOGGLE_SET not in cmds and dom == FULL_DOMAIN:
                        uid = make_unique_id(device_id, service_id, "full")
                        if uid not in created:
                            created.add(uid)
                            prefix = sdev_prefix(svc.get("serviceDeviceType") or "")
                            if prefix == "Ice Maker":
                                label = "Ice Bucket Full"
                            else:
                                label = f"{prefix} Full".strip()
                            coord_entities.append(
                                SmartHQToggleStateBinarySensor(
                                    hass, entry, device_id, service_id, label, uid
                                )
                            )
                        continue
                    if CMD_TOGGLE_SET in cmds or dom != FILTER_STATUS_DOMAIN:
                        continue
                    uid = make_unique_id(device_id, service_id, "filter_status")
                    if uid not in created:
                        created.add(uid)
                        coord_entities.append(
                            SmartHQToggleProblemBinarySensor(
                                hass, entry, device_id, service_id, "Filter Status", uid
                            )
                        )
                    continue

                if stype == FIRMWARE_SERVICE:
                    # Firmware update status is not exposed as a user-facing entity.
                    _LOGGER.debug("[BINARY_SENSOR] Blocking firmware service for %s", device_id[:8])
                    continue

                elif stype == DOOR_SERVICE:
                    uid = make_unique_id(device_id, service_id, "door")
                    if uid not in created:
                        created.add(uid)
                        dom = svc.get("domainType") or ""
                        tail = dom.split(".")[-1].replace("_", " ").title()
                        label = "Door" if tail == "Door" else f"{tail} Door"
                        coord_entities.append(
                            SmartHQDoorBinarySensor(hass, entry, device_id, service_id, label, uid)
                        )
                    door_services.setdefault(device_id, []).append(service_id)
                    coord_entities.extend(_new_door_flag_sensors(
                        hass, entry, device_id, service_id, svc.get("state") or {}, created,
                    ))

                elif stype == FILTER_SERVICE:
                    uid = make_unique_id(device_id, service_id, "filter")
                    if uid not in created:
                        created.add(uid)
                        dom = svc.get("domainType") or ""
                        label = dom.split(".")[-1].replace("_", " ").title() + " Filter"
                        coord_entities.append(
                            SmartHQFilterBinarySensor(hass, entry, device_id, service_id, label, uid)
                        )

                elif stype == CONNECT_SERVICE:
                    uid = make_unique_id(device_id, service_id, "connect")
                    if uid not in created:
                        created.add(uid)
                        dom = svc.get("domainType") or ""
                        label = dom.split(".")[-1].replace("_", " ").title() + " Connected"
                        coord_entities.append(
                            SmartHQConnectBinarySensor(hass, entry, device_id, service_id, label, uid)
                        )

                elif stype == STOPWATCH_SERVICE:
                    uid = make_unique_id(device_id, service_id, "sw_paused")
                    if uid not in created:
                        created.add(uid)
                        dom = svc.get("domainType") or ""
                        label = dom.split(".")[-1].replace("_", " ").title() + " Paused"
                        coord_entities.append(
                            SmartHQStopwatchPausedBinarySensor(hass, entry, device_id, service_id, label, uid)
                        )

                elif stype == ENHANCEDFEATURE_SERVICE:
                    uid = make_unique_id(device_id, service_id, "enhancedfeat")
                    if uid not in created:
                        created.add(uid)
                        coord_entities.append(
                            SmartHQEnhancedFeatureBinarySensor(hass, entry, device_id, service_id, uid)
                        )

                elif stype == DISHDRAWER_MODE_LEGACY_SERVICE:
                    # domain-derived label — cannot use static spec table
                    dom = svc.get("domainType") or ""
                    cycle_label = dom.split(".")[-1].replace("_", " ").title() if dom else "Dishdrawer"
                    uid = make_unique_id(device_id, service_id, "dishdrawer_mode_disabled")
                    if uid not in created:
                        created.add(uid)
                        coord_entities.append(
                            SmartHQDishwasherFaultBinarySensor(
                                hass, entry, device_id, service_id,
                                f"Dishdrawer {cycle_label} Disabled", "disabled",
                                BinarySensorDeviceClass.PROBLEM, uid,
                            )
                        )

                elif stype == FLEXDISPENSE_SERVICE:
                    dom = svc.get("domainType") or ""
                    label = dom.split(".")[-1].replace("_", " ").title() + " Flex Dispense Active"
                    uid = make_unique_id(device_id, service_id, "flexdispense_on")
                    if uid not in created:
                        created.add(uid)
                        coord_entities.append(
                            SmartHQDishwasherFaultBinarySensor(
                                hass, entry, device_id, service_id,
                                label, "on", BinarySensorDeviceClass.RUNNING, uid,
                            )
                        )

                # ── standard (data-driven) binary sensors ───────────────────
                elif stype in _STANDARD_BINARY_SPECS:
                    coord_entities.extend(_build_standard_binary_sensors(
                        hass, entry, device_id, service_id, stype, created,
                    ))
                    if any(f.optional for f in _STANDARD_BINARY_SPECS[stype]):
                        optional_services.setdefault(device_id, []).append((service_id, stype))
                    if stype in _RUN_STATE_SERVICES:
                        uid = make_unique_id(device_id, service_id, "running")
                        if uid not in created:
                            created.add(uid)
                            coord_entities.append(
                                SmartHQRunningBinarySensor(hass, entry, device_id, service_id, uid)
                            )

        if coord_entities:
            async_add_entities(coord_entities, update_before_add=True)

    @callback
    def _on_device_update() -> None:
        """Handle device update signal to discover new alerts and doors."""
        for device_id in _known_devices(hass, entry):
            new_list: List[BinarySensorEntity] = []
            for token in _iter_alert_tokens(hass, entry, device_id):
                uid = f"{DOMAIN}:{device_id}:alert:{token}"
                if uid in created:
                    continue
                created.add(uid)
                new_list.append(SmartHQAlertBinarySensor(hass, entry, device_id, token))
            snap_services = (
                ((_store(hass, entry).get(device_id) or {}).get("snapshot") or {}).get("services") or {}
            )
            for service_id in door_services.get(device_id, []):
                new_list.extend(_new_door_flag_sensors(
                    hass, entry, device_id, service_id, snap_services.get(service_id) or {}, created,
                ))
            for service_id, stype in optional_services.get(device_id, []):
                new_list.extend(_build_standard_binary_sensors(
                    hass, entry, device_id, service_id, stype, created,
                ))
            if new_list:
                _LOGGER.debug("[BINARY_SENSOR] add %d for %s", len(new_list), device_id[:8])
                async_add_entities(new_list)

    for device_id in _known_devices(hass, entry):
        entry.async_on_unload(
            async_dispatcher_connect(
                hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=device_id),
                _on_device_update,
            )
        )


# Alert codes GE sends are run-together words ("enhancedfeature.supportedchanged").
# Known full codes get a readable name; otherwise each part is looked up here
# and anything unknown is title-cased.
_ALERT_NAMES: dict[str, str] = {
    "door.open.freezer": "Freezer Door Open",
    "door.alarm.freezer": "Freezer Door Alarm",
    "left.door.alarm.freshfood": "Fresh Food Left Door Alarm",
    "right.door.alarm.freshfood": "Fresh Food Right Door Alarm",
    "right.doorindoor.alarm.freshfood": "Door-in-Door Alarm",
    "door.alarm.convertiblecompartment": "Convertible Drawer Door Alarm",
    "icemaker.full.freshfood": "Fresh Food Ice Maker Full",
    "pausedcycle": "Paused Cycle",
    "endofcycle": "Cycle Complete",
    "endofcycle.preheat": "Preheat Complete",
    "ota.update": "Firmware Update",
    "ota.update.critical": "Critical Firmware Update",
}
_ALERT_WORDS: dict[str, str] = {
    "contractormode": "Contractor Mode",
    "enhancedfeature": "Enhanced Feature",
    "supportedchanged": "Supported Changed",
    "freshfood": "Fresh Food",
    "icemaker": "Ice Maker",
    "waterfilter": "Water Filter",
    "ota": "OTA",
}


def _alert_name(token: str) -> str:
    code = token.replace(ALERT_PREFIX, "")
    if code in _ALERT_NAMES:
        return _ALERT_NAMES[code]
    return " ".join(_ALERT_WORDS.get(part, part.replace("_", " ").title()) for part in code.split("."))


class SmartHQAlertBinarySensor(BinarySensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, device_id: str, token: str) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._token = token
        # The whole alert code, not its last word: "door.open.freezer" and
        # "door.alarm.freezer" must not both become "Alert: Freezer".
        self._attr_name = f"Alert: {_alert_name(token)}"
        if token == END_OF_CYCLE_ALERT:
            # A finished cycle is news, not a fault.
            self._attr_name = _alert_name(token)
            self._attr_device_class = None
            self._attr_icon = "mdi:check-circle-outline"
        self._attr_unique_id = f"{DOMAIN}:{device_id}:alert:{token}"

    def _get_alert(self) -> dict:
        return (
            (_store(self.hass, self._entry).get(self._device_id) or {})
            .get("alerts", {})
            .get(self._token)
        ) or {}

    @property
    def is_on(self) -> bool | None:
        a = self._get_alert()
        if "active" in a:
            return bool(a["active"])
        if a:
            return True
        # No message yet: common alerts stay off, others are unknown rather than assumed cleared.
        if self._token in COMMON_ALERTS:
            return False
        # An idle dishwasher is not paused, whatever happened before the restart.
        if self._token == PAUSED_CYCLE_ALERT and any(
            dishwasher_is_idle(st) for st in _dishwasher_states(self.hass, self._entry, self._device_id)
        ):
            return False
        return None

    @property
    def extra_state_attributes(self) -> Dict[str, Any]:
        a = self._get_alert()
        attrs = {
            "token": self._token,
            "last_ts": a.get("last_ts"),
            "message": a.get("message"),
        }
        if a.get("cleared_by"):
            attrs["cleared_by"] = a["cleared_by"]
        return attrs

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        """Handle device update signal."""
        self.async_write_ha_state()


def _door_flags(st: dict) -> Dict[str, bool]:
    """Per-door booleans of a multi-door service.

    A refrigerator reports topLeftOpen, topRightOpen, topRightDoorInDoorOpen,
    middleOpen and bottomOpen instead of a single doorState.
    """
    return {k: v for k, v in st.items() if k.endswith("Open") and isinstance(v, bool)}


class SmartHQDoorBinarySensor(BinarySensorEntity):
    """Binary sensor for door open/close state (door service)."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.DOOR

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_id: str,
        service_id: str,
        label: str,
        unique_id: str,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._attr_name = label
        self._attr_unique_id = unique_id

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool:
        """Return True when any door is open."""
        st = self._get_state()
        raw = st.get("doorState") or st.get("state") or st.get("open")
        if raw is None:
            flags = _door_flags(st)
            if flags:
                return any(flags.values())
            # Toggle-shaped door services carry {"on": bool}. Checked last so a
            # genuine doorState always wins: ws_client normalises `enabled` and
            # `mode` into `on` for every service, so `on` may be present but
            # unrelated to the door.
            on = st.get("on")
            if isinstance(on, bool):
                return on
            raw = ""
        if isinstance(raw, bool):
            return raw
        return str(raw).lower() in {"open", "true", "1"}

    @property
    def extra_state_attributes(self) -> Dict[str, bool]:
        # topLeftOpen -> top_left_open
        flags = _door_flags(self._get_state())
        return {_camel_to_words(k).lower().replace(" ", "_"): v for k, v in flags.items()}

    @property
    def available(self) -> bool:
        return bool(self._get_state())

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


# Names for the per-door flags of a multi-door refrigerator (#77). The alarm
# each door raises when held open names its compartment (#76).
_DOOR_FLAG_NAMES: dict[str, str] = {
    "topLeftOpen": "Fresh Food Left Door",
    "topRightOpen": "Fresh Food Right Door",
    "topRightDoorInDoorOpen": "Door-in-Door",
    "middleOpen": "Convertible Drawer",
    "bottomOpen": "Freezer Door",
}


def _door_flag_name(flag: str) -> str:
    """Readable name of a door flag; unknown ones are spelled out ("upperOpen" → "Upper Door")."""
    if flag in _DOOR_FLAG_NAMES:
        return _DOOR_FLAG_NAMES[flag]
    words = _camel_to_words(flag[: -len("Open")]).title()
    return words if words.endswith("Door") else f"{words} Door".strip()


def _new_door_flag_sensors(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device_id: str,
    service_id: str,
    state: Dict[str, Any],
    created: set[str],
) -> List["SmartHQDoorFlagBinarySensor"]:
    """One door sensor per door flag in a door service's state, skipping those already made.

    A service with a single flag gets none: its door sensor already is that door.
    """
    result: List[SmartHQDoorFlagBinarySensor] = []
    flags = _door_flags(state)
    if len(flags) < 2:
        return result
    for flag in flags:
        uid = make_unique_id(device_id, service_id, f"door_{flag}")
        if uid in created:
            continue
        created.add(uid)
        result.append(SmartHQDoorFlagBinarySensor(hass, entry, device_id, service_id, flag, uid))
    return result


class SmartHQDoorFlagBinarySensor(BinarySensorEntity):
    """One door of a multi-door appliance, from its flag in the door service.

    The door service of a 4-door refrigerator reports each door separately
    (topLeftOpen, bottomOpen, …); SmartHQDoorBinarySensor shows whether any
    is open, this shows one.
    """

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.DOOR

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_id: str,
        service_id: str,
        flag: str,
        unique_id: str,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._flag = flag
        self._attr_name = _door_flag_name(flag)
        self._attr_unique_id = unique_id

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool | None:
        value = self._get_state().get(self._flag)
        return value if isinstance(value, bool) else None

    @property
    def available(self) -> bool:
        return isinstance(self._get_state().get(self._flag), bool)

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


class SmartHQToggleProblemBinarySensor(BinarySensorEntity):
    """Diagnostic binary sensor for a read-only toggle service (e.g. filter status).

    Routed here instead of switch.py because the service has no
    supportedCommands (CMD_TOGGLE_SET absent) — it can only be observed, not
    controlled. `on` means the condition needs attention (e.g. filter cleaning
    required).
    """

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_id: str,
        service_id: str,
        label: str,
        unique_id: str,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._attr_name = label
        self._attr_unique_id = unique_id

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool:
        return bool(self._get_state().get("on"))

    @property
    def available(self) -> bool:
        return bool(self._get_state())

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


# Services whose runStatus / cycleIndication say whether a cycle is under way.
_RUN_STATE_SERVICES = (DISHWASHER_STATE_V1_SERVICE, DISHWASHER_STATE_LEGACY_SERVICE)


class SmartHQRunningBinarySensor(BinarySensorEntity):
    """On while a dishwasher cycle is under way, paused included.

    Off while the dishwasher is off, idle or standing by, or waiting for a
    delayed start. Unknown while the service reports neither field.
    """

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = "Running"
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, device_id: str, service_id: str, unique_id: str) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._attr_unique_id = unique_id

    def _state(self) -> Dict[str, Any]:
        snapshot = (_store(self.hass, self._entry).get(self._device_id) or {}).get("snapshot") or {}
        return (snapshot.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> Optional[bool]:
        state = self._state()
        if "runStatus" not in state and "cycleIndication" not in state:
            return None
        if str(state.get("runStatus") or "").rsplit(".", 1)[-1].lower() == "delayed":
            return False
        return not dishwasher_is_idle(state)

    @property
    def available(self) -> bool:
        presence = (_dev_payload(self.hass, self._entry, self._device_id).get("presence") or {}).get("presence")
        return bool(self._state()) and presence in (None, "ONLINE")

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


class SmartHQConnectionBinarySensor(BinarySensorEntity):
    """Whether the appliance is connected to the SmartHQ cloud.

    Off while it is offline, for example after dropping off Wi-Fi; its other
    entities keep their last values then.
    """

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = "Connection"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, device_id: str, unique_id: str) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._attr_unique_id = unique_id

    def _presence(self) -> Dict[str, Any]:
        return (_store(self.hass, self._entry).get(self._device_id) or {}).get("presence") or {}

    @property
    def is_on(self) -> Optional[bool]:
        presence = self._presence().get("presence")
        return presence == "ONLINE" if presence else None

    @property
    def extra_state_attributes(self) -> Optional[Dict[str, Any]]:
        history = self._presence().get("history") or []
        latest = history[0] if history and isinstance(history[0], dict) else {}
        return {"last_change": latest["presenceTime"]} if latest.get("presenceTime") else None

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


class SmartHQToggleStateBinarySensor(SmartHQToggleProblemBinarySensor):
    """A read-only toggle that reports a state rather than a fault, such as an
    ice bucket that is full."""

    _attr_device_class = None
    _attr_entity_category = None
    _attr_icon = "mdi:snowflake"


class SmartHQFilterBinarySensor(BinarySensorEntity):
    """Binary sensor that is ON when a filter needs replacement (filter.v1 service)."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_id: str,
        service_id: str,
        label: str,
        unique_id: str,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._attr_name = label
        self._attr_unique_id = unique_id

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool:
        """Return True when filter replacement is needed."""
        st = self._get_state()
        # Common keys: filterStatus, state, replacementNeeded
        status = str(st.get("filterStatus") or st.get("state") or "").lower()
        if status in {"replace", "replacement_needed", "dirty", "problem", "true", "1"}:
            return True
        replacement = st.get("replacementNeeded")
        if isinstance(replacement, bool):
            return replacement
        return False

    @property
    def extra_state_attributes(self) -> dict:
        st = self._get_state()
        return {
            "filter_status": st.get("filterStatus") or st.get("state"),
            "life_remaining": st.get("lifeRemaining"),
        }

    @property
    def available(self) -> bool:
        return bool(self._get_state())

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


# ---------------------------------------------------------------------------
# Firmware update binary sensor
# ---------------------------------------------------------------------------

class SmartHQFirmwareUpdateBinarySensor(BinarySensorEntity):
    """Binary sensor that is ON when a firmware upgrade is available.

    Reads upgradeStatus from the WS snapshot; True when the status is anything
    other than 'idle' (e.g. 'available', 'delayed', 'downloading', 'updating').
    """

    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.UPDATE
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_has_entity_name = True
    _attr_entity_registry_enabled_default = False

    # Statuses that mean "no update pending"
    _IDLE_STATUSES = frozenset({"idle", ""})

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        device_id: str,
        service_id: str,
        unique_id: str,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._attr_unique_id = unique_id
        self._attr_name = "Firmware Update"

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool:
        st = self._get_state()
        status = str(st.get("upgradeStatus") or "").lower()
        return status not in self._IDLE_STATUSES

    @property
    def extra_state_attributes(self) -> dict:
        st = self._get_state()
        return {
            "upgrade_status": st.get("upgradeStatus"),
            "version_current": st.get("versionCurrent"),
            "version_available": st.get("versionAvailable"),
        }

    @property
    def available(self) -> bool:
        return bool(self._get_state())

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


# ---------------------------------------------------------------------------
# connect.v1 binary sensor
# ---------------------------------------------------------------------------

class SmartHQConnectBinarySensor(BinarySensorEntity):
    """Binary sensor for connect.v1 — ON when overallState > 0 (connected)."""

    _attr_should_poll = False
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_has_entity_name = True

    def __init__(self, hass, entry, device_id, service_id, label, unique_id):
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._attr_name = label
        self._attr_unique_id = unique_id

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool:
        return bool(self._get_state().get("overallState", 0))

    @property
    def available(self) -> bool:
        return "overallState" in self._get_state()

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


# ---------------------------------------------------------------------------
# stopwatch paused binary sensor
# ---------------------------------------------------------------------------

class SmartHQStopwatchPausedBinarySensor(BinarySensorEntity):
    """Binary sensor for stopwatch — ON when paused."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, hass, entry, device_id, service_id, label, unique_id):
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._attr_name = label
        self._attr_unique_id = unique_id
        self._attr_icon = "mdi:timer-pause"

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool:
        return bool(self._get_state().get("paused", False))

    @property
    def available(self) -> bool:
        return "paused" in self._get_state()

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


# ---------------------------------------------------------------------------
# enhancedfeature.v1 binary sensor
# ---------------------------------------------------------------------------

class SmartHQEnhancedFeatureBinarySensor(BinarySensorEntity):
    """Binary sensor for enhancedfeature.v1 — ON when any feature is enabled."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hass, entry, device_id, service_id, unique_id):
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._attr_name = "Enhanced Features Enabled"
        self._attr_unique_id = unique_id
        self._attr_icon = "mdi:star-check"

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool:
        ids = self._get_state().get("enabledFeaturesIds") or []
        return bool(ids)

    @property
    def available(self) -> bool:
        st = self._get_state()
        return "enabledFeaturesIds" in st or "lastTransactionId" in st

    @property
    def extra_state_attributes(self) -> dict:
        st = self._get_state()
        return {
            "enabled_feature_ids": st.get("enabledFeaturesIds"),
            "last_transaction_id": st.get("lastTransactionId"),
        }

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


# ---------------------------------------------------------------------------
# dishwasher.state fault binary sensor
# ---------------------------------------------------------------------------

class SmartHQDishwasherFaultBinarySensor(BinarySensorEntity):
    """Binary sensor for dishwasher.state — criticalFaultActive / nonCriticalFaultActive."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, hass, entry, device_id, service_id, label, state_key, dev_cls, unique_id):
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._state_key = state_key
        self._attr_name = label
        self._attr_device_class = dev_cls
        self._attr_unique_id = unique_id

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool:
        return bool(self._get_state().get(self._state_key, False))

    @property
    def available(self) -> bool:
        return self._state_key in self._get_state()

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()

# ---------------------------------------------------------------------------
# pizzaoven.reminders reminder status binary sensor
# ---------------------------------------------------------------------------

class SmartHQCoffeeBrewerStatusBinarySensor(BinarySensorEntity):
    """Binary sensor for coffeebrewer.v2 boolean status flags.

    Covers: potPresent, outOfWater, outOfBeans, cleanBrewBasket.
    State is read from the WS snapshot store so it updates in real-time.
    """

    _attr_should_poll = False
    _attr_has_entity_name = True

    _ICONS: dict[str, str] = {
        "potPresent":      "mdi:coffee-maker",
        "outOfWater":      "mdi:water-off",
        "outOfBeans":      "mdi:coffee-off",
        "cleanBrewBasket": "mdi:broom",
    }

    def __init__(
        self,
        hass,
        entry,
        device_id: str,
        service_id: str,
        label: str,
        state_key: str,
        dev_cls,
        unique_id: str,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._state_key = state_key
        self._attr_name = label
        self._attr_device_class = dev_cls
        self._attr_unique_id = unique_id
        self._attr_icon = self._ICONS.get(state_key, "mdi:coffee")

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool:
        return bool(self._get_state().get(self._state_key, False))

    @property
    def available(self) -> bool:
        return self._state_key in self._get_state()

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()


class SmartHQReminderBinarySensor(BinarySensorEntity):
    """Binary sensor for pizzaoven.reminders — ON when reminder is enabled."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _ENABLED_TOKEN = "cloud.smarthq.type.reminder.status.enabled"

    def __init__(self, hass, entry, device_id, service_id, label, state_key, unique_id):
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._state_key = state_key
        self._attr_name = label
        self._attr_unique_id = unique_id
        self._attr_icon = "mdi:bell"

    def _get_state(self) -> dict:
        store = _store(self.hass, self._entry)
        snap = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snap.get("services") or {}).get(self._service_id) or {}

    @property
    def is_on(self) -> bool:
        return self._get_state().get(self._state_key) == self._ENABLED_TOKEN

    @property
    def available(self) -> bool:
        return self._state_key in self._get_state()

    @property
    def device_info(self):
        return _device_info_for(self.hass, self._entry, self._device_id)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_DEVICE_UPDATED.format(device_id=self._device_id),
                self._signal_update,
            )
        )
        self.async_write_ha_state()

    @callback
    def _signal_update(self) -> None:
        self.async_write_ha_state()
