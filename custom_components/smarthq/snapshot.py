"""An appliance's service snapshot in the store, built from GET /v2/device."""

from __future__ import annotations

from typing import Any, Dict


def services_from_item(item: Dict[str, Any]) -> tuple[Dict[str, Any], Dict[Any, str]]:
    """Snapshot services and index from a GET /v2/device response.

    services: {serviceId: state, plus serviceType, domainType and, when given,
    serviceDeviceType, label, name and config}; the same shape ws_client.py
    keeps. index: {(serviceType, domainType): serviceId}.
    """
    services_map: Dict[str, Any] = {}
    index_map: Dict[Any, str] = {}
    for svc in item.get("services") or []:
        if not isinstance(svc, dict):
            continue
        sid = str(svc.get("serviceId") or "")
        stype = str(svc.get("serviceType") or "")
        dtype = str(svc.get("domainType") or "")
        state = svc.get("state") or {}
        if sid:
            full_state = dict(state) if isinstance(state, dict) else {}
            full_state["serviceType"] = stype
            full_state["domainType"] = dtype
            for key in ("serviceDeviceType", "label", "name", "config"):
                if key in svc:
                    full_state[key] = svc[key]
            services_map[sid] = full_state
        if stype and dtype and sid:
            index_map[(stype, dtype)] = sid
    return services_map, index_map


def apply_device_item(dev: Dict[str, Any], item: Any) -> bool:
    """Put a fresh GET /v2/device response into an appliance's store entry.

    Each service the response lists replaces its earlier state. False, and
    nothing changed, when the response lists no services.
    """
    if not isinstance(item, dict) or not isinstance(item.get("services"), list):
        return False
    services, index = services_from_item(item)
    snapshot = dev.setdefault("snapshot", {})
    snapshot["raw"] = item
    snapshot.setdefault("services", {}).update(services)
    snapshot.setdefault("index", {}).update(index)
    return True
