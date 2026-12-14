"""Event platform for SmartHQ: one "Alert" event entity per appliance.

GE sends an alert each time something happens on an appliance: a dishwasher
cycle ends, a refrigerator door is held open, the oven finishes preheating.
The "Alert: …" binary sensors latch on the first one, and many are never
cleared by the cloud. This entity fires on every alert instead, so an
automation can trigger on each one:

    trigger:
      - trigger: state
        entity_id: event.dishwasher_alert
        attribute: event_type
        to: endofcycle

Event types are the alert codes without "cloud.smarthq.alert." ("endofcycle",
"door.alarm.freezer", "cooktop.on"). A code not seen before is added when it
first arrives. The alert body (serial number, account IDs) is not exposed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import logging
from typing import Any, Dict, Iterable, List, Optional, Self

from homeassistant.components.event import EventEntity, EventExtraStoredData
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DEFAULT_NAME, DOMAIN, MANUFACTURER
from .service_registry import (
    ALERT_PREFIX,
    COMMON_ALERTS,
    DISHWASHER_CYCLE_ALERTS,
    DISHWASHER_STATE_SERVICE,
)

_LOGGER = logging.getLogger(__name__)

ALERT_EVENT = "smarthq_alert"


def alert_event_type(alert_type: str) -> str:
    """Event type of an alert: its code without the common prefix."""
    return alert_type[len(ALERT_PREFIX):] if alert_type.startswith(ALERT_PREFIX) else alert_type


def _parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    parsed = dt_util.parse_datetime(value)
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.UTC)
    return parsed


@dataclass
class AlertEventStoredData(EventExtraStoredData):
    """Event data plus the time of the last alert of each type, kept across restarts."""

    last_alert_times: Dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, restored: dict[str, Any]) -> Self | None:
        try:
            return cls(
                restored["last_event_type"],
                restored["last_event_attributes"],
                dict(restored.get("last_alert_times") or {}),
            )
        except KeyError:
            return None


def _store(hass: HomeAssistant, entry: ConfigEntry) -> Dict[str, Any]:
    return (hass.data.get(DOMAIN, {}).get(entry.entry_id) or {}).get("store") or {}


def _initial_event_types(hass: HomeAssistant, entry: ConfigEntry, device_id: str) -> List[str]:
    """Alerts every appliance can send, a dishwasher's cycle alerts, and any already received."""
    device = _store(hass, entry).get(device_id) or {}
    tokens: List[str] = list(COMMON_ALERTS)
    services = ((device.get("snapshot") or {}).get("services") or {}).values()
    if any(
        isinstance(st, dict) and str(st.get("serviceType") or "").startswith(DISHWASHER_STATE_SERVICE)
        for st in services
    ):
        tokens.extend(DISHWASHER_CYCLE_ALERTS)
    tokens.extend(t for t in (device.get("alerts") or {}) if isinstance(t, str) and t.startswith(ALERT_PREFIX))
    return sorted({alert_event_type(t) for t in tokens})


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add one Alert event entity per appliance."""
    entities = [
        SmartHQAlertEvent(hass, entry, device_id, _initial_event_types(hass, entry, device_id))
        for device_id in _store(hass, entry)
    ]
    if entities:
        async_add_entities(entities)


class SmartHQAlertEvent(EventEntity):
    """Fires once for every alert an appliance sends."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = "Alert"
    _attr_icon = "mdi:bell-ring-outline"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, device_id: str, event_types: Iterable[str]) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._attr_unique_id = f"{DOMAIN}:{device_id}:alert_event"
        self._attr_event_types = list(event_types)
        # event type -> time of the last alert of that type that fired
        self._last_alert_times: Dict[str, datetime] = {}

    @property
    def device_info(self) -> Dict[str, Any]:
        info = (_store(self.hass, self._entry).get(self._device_id) or {}).get("info") or {}
        return {
            "identifiers": {(DOMAIN, self._device_id)},
            "manufacturer": MANUFACTURER,
            "name": info.get("nickname") or info.get("name") or DEFAULT_NAME,
            "model": info.get("model") or info.get("deviceType") or "",
        }

    @property
    def extra_restore_state_data(self) -> AlertEventStoredData:
        base = super().extra_restore_state_data
        return AlertEventStoredData(
            base.last_event_type,
            base.last_event_attributes,
            {event_type: when.isoformat() for event_type, when in self._last_alert_times.items()},
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_extra_data()
        stored = AlertEventStoredData.from_dict(last.as_dict()) if last else None
        if stored:
            for event_type, value in stored.last_alert_times.items():
                if (when := _parse_time(value)) is not None:
                    self._last_alert_times[event_type] = when
            self._learn(stored.last_alert_times)
        self.async_on_remove(self.hass.bus.async_listen(ALERT_EVENT, self._handle_alert))

    def _learn(self, event_types: Iterable[str]) -> bool:
        """Add event types not seen before; True when the list changed."""
        new = [t for t in event_types if t not in self._attr_event_types]
        if new:
            self._attr_event_types = sorted({*self._attr_event_types, *new})
        return bool(new)

    @callback
    def _handle_alert(self, event: Event) -> None:
        data = event.data
        if data.get("device_id") != self._device_id or data.get("active") is False:
            return  # another appliance, or a clear
        alert_type = data.get("alert_type")
        if not isinstance(alert_type, str) or not alert_type:
            return
        body = data.get("data") if isinstance(data.get("data"), dict) else {}
        event_type = alert_event_type(alert_type)
        alert_time = _parse_time(body.get("lastAlertTime"))
        previous = self._last_alert_times.get(event_type)
        if alert_time is not None and previous is not None and alert_time <= previous:
            # The cloud resends the last alert on reconnect; it already fired.
            _LOGGER.debug("[ALERT_EVENT] %s: %s at %s already fired", self._device_id[:8], event_type, alert_time)
            return
        if alert_time is not None:
            self._last_alert_times[event_type] = alert_time
        self._learn([event_type])
        attributes: Dict[str, Any] = {
            "alert_type": alert_type,
            "alert_time": alert_time.isoformat() if alert_time else None,
        }
        message = body.get("message") or body.get("title")
        if message:
            attributes["message"] = message
        self._trigger_event(event_type, attributes)
        self.async_write_ha_state()
