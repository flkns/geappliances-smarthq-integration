"""Options of the cycle set on a dishwasher, and the command that changes them.

dishwasher.state.v1 reports the cycle set on the dishwasher ("mode") and its
options: washZone, washTemp, heatedDry, bottleWash, steam, silverwareWash.
Each cycle is a dishwasher.mode.v1 service. Its config names the options the
cycle takes, "<option>Supported", and the values of a choice,
"<option>Available"; the Rinse cycle of a PDT755 takes only washZone,
bottleWash and delayStart.

GE publishes no format for the options in a command. They are sent with the
cycle's dishwasher.mode.v1.set command, under the names the config and the
state use. The cloud checks a command against a schema it does not publish
and answers a key it lacks with 400 "#/command: extraneous key [delayStart]
is not permitted". delayStart was the only key it named when the cycle's
options were sent with it, so the delay is left out, and no option is
changed while the dishwasher counts down a delayed start the change could
cancel. Any other key the cloud names this way is left out and the change
sent again; if it refuses the changed option itself, the user sees its
answer.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from homeassistant.exceptions import HomeAssistantError

from .service_registry import CYCLETIMER_SERVICE, DISHWASHER_STATE_V1_SERVICE

_LOGGER = logging.getLogger(__name__)

DISHWASHER_MODE_V1_SERVICE = "cloud.smarthq.service.dishwasher.mode.v1"

# Options with a choice of values: state key → entity name
OPTION_CHOICES: Dict[str, str] = {
    "washZone": "Wash Zone",
    "washTemp": "Wash Temp",
    "heatedDry": "Heated Dry",
}
# On/off options: state key → entity name
OPTION_TOGGLES: Dict[str, str] = {
    "bottleWash": "Bottle Jets",
    "steam": "Steam",
    "silverwareWash": "Silverware Jets",
}
DELAY_DOMAIN = "cloud.smarthq.domain.delay"
# The cloud's answer to a key the command schema lacks
_EXTRANEOUS_KEY = re.compile(r"extraneous key \[([^\]]+)\]")

_VALUE_NAMES = {
    "addedheat": "Added Heat",
    "maxdry": "Max Dry",
    "saniandboost": "Sani and Boost",
}


def option_value_name(token: Any) -> Optional[str]:
    """"cloud.smarthq.type.dishwasher.heateddry.addedheat" → "Added Heat"."""
    if not isinstance(token, str) or not token:
        return None
    tail = token.rsplit(".", 1)[-1].lower()
    return _VALUE_NAMES.get(tail, tail.replace("_", " ").title())


def state_service(services: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """(serviceId, state) of the dishwasher.state.v1 service, or ("", {})."""
    for sid, state in services.items():
        if isinstance(state, dict) and state.get("serviceType") == DISHWASHER_STATE_V1_SERVICE:
            return sid, state
    return "", {}


def current_cycle(services: Dict[str, Any], state: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """(serviceId, snapshot entry) of the cycle set on the dishwasher, or ("", {})."""
    mode = state.get("mode")
    if not mode:
        return "", {}
    for sid, svc in services.items():
        if (
            isinstance(svc, dict)
            and svc.get("serviceType") == DISHWASHER_MODE_V1_SERVICE
            and svc.get("domainType") == mode
        ):
            return sid, svc
    return "", {}


def cycle_accepts(cycle: Dict[str, Any], key: str) -> bool:
    """Whether the cycle's config lists the option."""
    config = cycle.get("config") or {}
    return f"{key}Supported" in config or f"{key}Available" in config


def choices(cycle: Dict[str, Any], key: str) -> List[str]:
    """Values the cycle offers for a choice option."""
    values = (cycle.get("config") or {}).get(f"{key}Available") or []
    return [value for value in values if isinstance(value, str)]


def delay_seconds_remaining(services: Dict[str, Any]) -> float:
    """Seconds left before a delayed start, from the delay timer; 0 without one."""
    for svc in services.values():
        if (
            isinstance(svc, dict)
            and svc.get("serviceType") == CYCLETIMER_SERVICE
            and svc.get("domainType") == DELAY_DOMAIN
        ):
            value = svc.get("secondsRemaining")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return value
    return 0


def option_parameters(state: Dict[str, Any], cycle: Dict[str, Any], change: Dict[str, Any]) -> Dict[str, Any]:
    """The options the cycle takes, as the dishwasher has them, with the change applied."""
    params: Dict[str, Any] = {}
    for key in (*OPTION_CHOICES, *OPTION_TOGGLES):
        if key in change:
            params[key] = change[key]
        elif key in state and cycle_accepts(cycle, key):
            params[key] = state[key]
    return params


async def async_send_options(
    client, device_id: str, services: Dict[str, Any], change: Dict[str, Any], name: str
) -> None:
    """Send the current cycle again with one option changed."""
    _, state = state_service(services)
    cycle_sid, cycle = current_cycle(services, state)
    if not cycle_sid:
        raise HomeAssistantError("The dishwasher reports no cycle to change.")
    key = next(iter(change))
    if not cycle_accepts(cycle, key):
        raise HomeAssistantError(f"The current cycle has no {name} option.")
    if delay_seconds_remaining(services) > 0:
        raise HomeAssistantError(
            f"The dishwasher is waiting for a delayed start, and changing {name} now could cancel it."
        )
    if client is None:
        raise HomeAssistantError("SmartHQ is not connected.")
    params = option_parameters(state, cycle, change)
    while True:
        try:
            await client.async_set_dishwasher_mode(
                device_id, cycle_sid, cycle.get("domainType") or "", options=params,
            )
            return
        except Exception as err:  # noqa: BLE001 - shown to the user as is
            refused = set(_EXTRANEOUS_KEY.findall(str(err))) & set(params)
            if not refused or key in refused:
                raise HomeAssistantError(f"The dishwasher did not take the {name} change: {err}") from err
            # Each pass drops a key, so this ends.
            _LOGGER.warning("Sending the dishwasher option change again without %s, which SmartHQ refuses",
                            sorted(refused))
            params = {k: v for k, v in params.items() if k not in refused}
