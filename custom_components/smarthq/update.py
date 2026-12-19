"""Firmware updates GE offers for an appliance or its Wi-Fi module.

Read-only. Installing firmware stays with the SmartHQ app: the integration
blocks firmware commands as a sensitive operation (see service_registry.py).
These entities show the installed and offered versions, so an available
update appears under Settings → Updates.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .device import appliance_device_info
from .dispatcher import SIGNAL_DEVICE_UPDATED
from .service_registry import FIRMWARE_SERVICE, make_unique_id

_LOGGER = logging.getLogger(__name__)

# serviceDeviceType tail → entity name
_PARTS = {"appliance": "Firmware", "wifi": "Wi-Fi Firmware"}


def _version(value: Any) -> Optional[str]:
    """A version, or None for what says nothing ("", "0.0.0.0")."""
    version = str(value or "")
    return version if version.strip("0.") else None


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    store = (hass.data.get(DOMAIN, {}).get(entry.entry_id) or {}).get("store") or {}
    entities = []
    for device_id, dev in store.items():
        if not isinstance(dev, dict):
            continue
        services = (dev.get("snapshot") or {}).get("services") or {}
        for service_id, state in services.items():
            if not isinstance(state, dict) or state.get("serviceType") != FIRMWARE_SERVICE:
                continue
            part = str(state.get("serviceDeviceType") or "").rsplit(".", 1)[-1].lower()
            # A part that reports no version has nothing to show (a range's
            # appliance firmware reads 0.0.0.0).
            if part in _PARTS and _version(state.get("versionCurrent")):
                entities.append(SmartHQFirmwareUpdate(hass, entry, device_id, service_id, part))
    if entities:
        async_add_entities(entities)


class SmartHQFirmwareUpdate(UpdateEntity):
    """The firmware of an appliance or of its Wi-Fi module."""

    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_device_class = UpdateDeviceClass.FIRMWARE

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, device_id: str, service_id: str, part: str) -> None:
        self.hass = hass
        self._entry = entry
        self._device_id = device_id
        self._service_id = service_id
        self._attr_name = _PARTS[part]
        self._attr_title = "Appliance firmware" if part == "appliance" else "Wi-Fi module firmware"
        self._attr_unique_id = make_unique_id(device_id, service_id, "firmware_update")

    def _state(self) -> Dict[str, Any]:
        store = (self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id) or {}).get("store") or {}
        snapshot = (store.get(self._device_id) or {}).get("snapshot") or {}
        return (snapshot.get("services") or {}).get(self._service_id) or {}

    @property
    def installed_version(self) -> Optional[str]:
        return _version(self._state().get("versionCurrent"))

    @property
    def latest_version(self) -> Optional[str]:
        return _version(self._state().get("versionAvailable")) or self.installed_version

    @property
    def in_progress(self) -> bool:
        status = str(self._state().get("upgradeStatus") or "").rsplit(".", 1)[-1].lower()
        return any(word in status for word in ("progress", "download", "install"))

    @property
    def release_summary(self) -> Optional[str]:
        if self.latest_version and self.latest_version != self.installed_version:
            return "Install it from the appliance's page in the SmartHQ app."
        return None

    @property
    def available(self) -> bool:
        return bool(self._state())

    @property
    def device_info(self) -> Dict[str, Any]:
        return appliance_device_info(self.hass, self._entry, self._device_id)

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
