"""Diagnostics: what each appliance publishes and the entities made from it.

"Download diagnostics" on the SmartHQ integration exports every appliance; on a
device page it exports that appliance. Each service lists its type, domain,
serviceDeviceType, supported commands, config and state, next to the entities
created from it, so a service that no entity covers stands out. Serial
numbers, MAC and e-mail addresses, tokens and long opaque IDs are redacted.
The config entry's data, which holds the OAuth tokens, is left out.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_platform
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

REDACTED = "**REDACTED**"

_SENSITIVE_KEY_PARTS = (
    "serial", "email", "token", "password", "secret", "address", "ssid",
    "latitude", "longitude", "phone", "postal",
)
# Device, service, rule and user IDs: long, and with at least one digit.
_OPAQUE_ID = re.compile(r"(?=.*\d)[0-9A-Za-z_-]{16,}")
# Keys the store adds to a service's state; listed on their own.
_SERVICE_META = frozenset(
    {"serviceType", "domainType", "serviceDeviceType", "config", "label", "name"}
)


def redact(value: Any) -> Any:
    """Copy value as plain JSON, with personal data and opaque IDs replaced."""
    if isinstance(value, dict):
        return {str(key): _redact_item(str(key), item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [redact(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _redact_item(key: str, value: Any) -> Any:
    low = key.lower()
    if value is not None and (
        any(part in low for part in _SENSITIVE_KEY_PARTS) or low.endswith("mac")
    ):
        return REDACTED
    if low.endswith("id") and isinstance(value, str) and _OPAQUE_ID.fullmatch(value):
        return REDACTED
    return redact(value)


def _mentions(unique_id: str, ident: str) -> bool:
    """Whether a unique ID was built from ident.

    Unique IDs join the device ID, the service or rule ID and a suffix with "_"
    or ":" ("{device}_{service}_toggle", "smarthq:{device}:sensor:{service}:value").
    """
    return bool(ident) and re.search(
        rf"(?:^|[_:]){re.escape(ident)}(?:[_:]|$)", unique_id or ""
    ) is not None


def _device_entities(hass: HomeAssistant, entry: ConfigEntry, device_id: str) -> list:
    registry = er.async_get(hass)
    return [
        ent for ent in er.async_entries_for_config_entry(registry, entry.entry_id)
        if _mentions(ent.unique_id, device_id)
    ]


def _grouped_services(
    hass: HomeAssistant, entry: ConfigEntry, device_id: str
) -> dict[str, set[str]]:
    """Service ID -> entity IDs of entities built from a group of services.

    One select covers every dishwasher or laundry cycle service, but its unique
    ID names one service at most. Those entities keep the group in _all_svcs.
    """
    grouped: dict[str, set[str]] = {}
    for platform in entity_platform.async_get_platforms(hass, DOMAIN):
        if getattr(platform.config_entry, "entry_id", None) != entry.entry_id:
            continue
        for entity in platform.entities.values():
            services = getattr(entity, "_all_svcs", None)
            if not entity.entity_id or not isinstance(services, list):
                continue
            if not _mentions(entity.unique_id or "", device_id):
                continue
            for svc in services:
                if isinstance(svc, dict):
                    sid = str(svc.get("serviceId") or svc.get("id") or "")
                    if sid:
                        grouped.setdefault(sid, set()).add(entity.entity_id)
    return grouped


def _entities_for(entities: list, grouped: dict[str, set[str]], ident: str) -> list:
    """Registry entries of the entities made from a service or settings rule."""
    return [
        ent for ent in entities
        if _mentions(ent.unique_id, ident) or ent.entity_id in grouped.get(ident, ())
    ]


def entity_ids_by_service(
    hass: HomeAssistant, entry: ConfigEntry, device_id: str, service_ids: Iterable[str]
) -> dict[str, list[str]]:
    """Entity IDs created from each of the given services of one appliance."""
    entities = _device_entities(hass, entry, device_id)
    grouped = _grouped_services(hass, entry, device_id)
    return {
        sid: sorted(ent.entity_id for ent in _entities_for(entities, grouped, sid))
        for sid in service_ids
    }


def _describe(hass: HomeAssistant, ent) -> str:
    """entity_id (friendly name): state unit."""
    if ent.disabled_by:
        return f"{ent.entity_id} (disabled)"
    state = hass.states.get(ent.entity_id)
    if state is None:
        return f"{ent.entity_id} (not loaded)"
    name = state.attributes.get("friendly_name")
    unit = state.attributes.get("unit_of_measurement")
    return (
        f"{ent.entity_id}{f' ({name})' if name else ''}: "
        f"{state.state}{f' {unit}' if unit else ''}"
    )


def _raw_services(bucket: dict, device_id: str, snapshot: dict) -> list[dict]:
    """Services as GET /v2/device returned them, with config and supportedCommands."""
    raw = (snapshot.get("raw") or {}).get("services")
    if not isinstance(raw, list):
        coordinator = bucket.get("coordinator") or bucket.get("coord")
        data = getattr(coordinator, "data", None)
        device = data.get(device_id) if isinstance(data, dict) else None
        raw = ((device or {}).get("item") or {}).get("services")
    return [svc for svc in raw if isinstance(svc, dict)] if isinstance(raw, list) else []


def _device_data(
    hass: HomeAssistant, entry: ConfigEntry, bucket: dict, device_id: str
) -> dict[str, Any]:
    dev = (bucket.get("store") or {}).get(device_id) or {}
    info = dev.get("info") or {}
    snapshot = dev.get("snapshot") or {}
    live = snapshot.get("services") or {}
    raw = {
        str(svc.get("serviceId") or ""): svc
        for svc in _raw_services(bucket, device_id, snapshot)
    }
    entities = _device_entities(hass, entry, device_id)
    grouped = _grouped_services(hass, entry, device_id)
    matched: set[str] = set()

    def entities_of(ident: str) -> list[str]:
        found = _entities_for(entities, grouped, ident)
        matched.update(ent.entity_id for ent in found)
        return sorted(_describe(hass, ent) for ent in found)

    services = []
    for sid in [*raw, *(sid for sid in live if sid not in raw)]:
        if not sid:
            continue
        item = raw.get(sid) or {}
        state = live.get(sid)
        if not isinstance(state, dict):
            state = item.get("state") if isinstance(item.get("state"), dict) else {}
        services.append({
            "type": item.get("serviceType") or state.get("serviceType"),
            "domain": item.get("domainType") or state.get("domainType"),
            "device": item.get("serviceDeviceType") or state.get("serviceDeviceType"),
            "supported_commands": redact(item.get("supportedCommands") or []),
            "config": redact(item.get("config") or state.get("config") or {}),
            "state": redact({k: v for k, v in state.items() if k not in _SERVICE_META}),
            "entities": entities_of(sid),
        })

    settings = [
        {**redact(setting), "entities": entities_of(str(setting.get("id") or ""))}
        for setting in dev.get("settings") or []
        if isinstance(setting, dict)
    ]
    alerts = {
        str(alert_type): {
            "active": alert.get("active"),
            "last_alert": alert.get("last_ts"),
            "message": alert.get("message"),
        }
        for alert_type, alert in (dev.get("alerts") or {}).items()
        if isinstance(alert, dict)
    }
    return {
        "nickname": info.get("nickname"),
        "model": info.get("model"),
        "device_type": info.get("deviceType") or snapshot.get("deviceType"),
        "firmware": info.get("firmwareRevision"),
        "presence": redact(dev.get("presence") or {}),
        "services_without_entities": [
            " | ".join(str(svc[key] or "?") for key in ("type", "domain", "device"))
            for svc in services
            if not svc["entities"]
        ],
        "services": services,
        "settings": settings,
        "alerts": alerts,
        "other_entities": sorted(
            _describe(hass, ent) for ent in entities if ent.entity_id not in matched
        ),
    }


async def _calculated_metrics(bucket: dict, device_id: str) -> Any:
    """What GE's instant calculated-metrics endpoint returns for the appliance.

    Nothing reads it yet. It may hold power use, which the integration could
    then show; the export says whether it does.
    """
    api = bucket.get("api")
    try:
        return redact(await asyncio.wait_for(api.async_get_instant_metrics(device_id), timeout=15))
    except Exception as err:  # noqa: BLE001 - reported in the export, nothing more
        return {"error": f"{type(err).__name__}: {err}"[:300]}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Every appliance on the account."""
    bucket = hass.data.get(DOMAIN, {}).get(entry.entry_id) or {}
    store = bucket.get("store") or {}
    device_ids = [device_id for device_id, dev in store.items() if isinstance(dev, dict)]
    devices = [_device_data(hass, entry, bucket, device_id) for device_id in device_ids]
    metrics = await asyncio.gather(*(_calculated_metrics(bucket, did) for did in device_ids))
    for device, probe in zip(devices, metrics):
        device["calculated_metrics"] = probe
    return {"devices": devices}


async def async_get_device_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry, device: dr.DeviceEntry
) -> dict[str, Any]:
    """One appliance."""
    bucket = hass.data.get(DOMAIN, {}).get(entry.entry_id) or {}
    device_id = next(
        (ident[1] for ident in device.identifiers if ident[0] == DOMAIN), None
    )
    if not device_id or not isinstance((bucket.get("store") or {}).get(device_id), dict):
        return {"error": "This appliance is not loaded."}
    data = _device_data(hass, entry, bucket, device_id)
    data["calculated_metrics"] = await _calculated_metrics(bucket, device_id)
    return data
