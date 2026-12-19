"""The Home Assistant device an appliance's entities belong to."""

from __future__ import annotations

from typing import Any, Dict

from .const import DEFAULT_NAME, DOMAIN, MANUFACTURER
from .service_registry import appliance_firmware


def appliance_device_info(hass, entry, device_id: str) -> Dict[str, Any]:
    """Device info for an appliance, the same from every platform.

    The device registry keeps whatever an entity registered last, so every
    entity must describe the device alike. The firmware is left out while it
    is unknown: an empty value would replace a known one (each platform used
    to send "" from firmwareRevision, which SmartHQ does not fill in).
    """
    bucket = hass.data.get(DOMAIN, {}).get(entry.entry_id) or {}
    dev = (bucket.get("store") or {}).get(device_id) or {}
    info = dev.get("info") or {}
    device_info: Dict[str, Any] = {
        "identifiers": {(DOMAIN, device_id)},
        "manufacturer": MANUFACTURER,
        "name": info.get("nickname") or info.get("name") or DEFAULT_NAME,
        "model": info.get("model") or info.get("deviceType") or None,
    }
    services = ((dev.get("snapshot") or {}).get("services") or {}).values()
    firmware = appliance_firmware(services) or info.get("firmwareRevision")
    if firmware:
        device_info["sw_version"] = firmware
    return device_info
