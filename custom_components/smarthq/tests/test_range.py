"""A range on the v2 API: notification rules, the cooktop-on alert, and names without the device name."""

from custom_components.smarthq.button import async_setup_entry as button_setup
from custom_components.smarthq.select import async_setup_entry as select_setup
from custom_components.smarthq.service_registry import (
    COOKING_MODE_SERVICE,
    COOKTOP_ON_ALERT,
    alerts_ended_by,
)
from custom_components.smarthq.switch import SmartHQSettingSwitch, async_setup_entry as switch_setup

from .appliance_fixtures import RANGE_ID, make_hass, run_platform, service


def _setting(rule_id: str, title: str) -> dict:
    return {"id": rule_id, "type": "BOOLEAN", "title": title, "current": True}


def test_notification_rules_say_they_are_notifications():
    """ "Is On" is a notification rule, not a power switch (#22)."""
    hass, entry = make_hass(
        {RANGE_ID: []},
        names={RANGE_ID: "Range"},
        settings={RANGE_ID: [
            _setting("rule-1", "Is On"),
            _setting("rule-2", "Range Preheat Complete"),
            _setting("rule-3", "Cooktop On"),
            _setting("rule-4", "Door Alert"),
        ]},
    )
    switches = [e for e in run_platform(switch_setup, hass, entry) if isinstance(e, SmartHQSettingSwitch)]
    assert sorted(e._attr_name for e in switches) == [
        "Cooktop On Notification",
        "Door Alert",
        "Is On Notification",
        "Preheat Complete Notification",
    ]


def test_cooktop_off_ends_the_cooktop_on_alert():
    """The cooktop-on alert is never cleared by the cloud (#93); a cooktop status of off ends it."""
    assert alerts_ended_by({"cooktopStatus": "cloud.smarthq.type.cooktopstatus.off"}) == {COOKTOP_ON_ALERT}
    assert alerts_ended_by({"cooktopStatus": "cloud.smarthq.type.cooktopstatus.on"}) == set()
    assert alerts_ended_by({}) == set()


def test_cooking_controls_are_named_without_the_device_name():
    """has_entity_name already puts "Range" in front: no "Range Range Cook Mode"."""
    bake = service(
        "svc-bake", COOKING_MODE_SERVICE, "cloud.smarthq.domain.cooking.bake", "cloud.smarthq.device.oven",
        cmds=["cloud.smarthq.command.cooking.mode.v1.set", "cloud.smarthq.command.cooking.mode.v1.start"],
        config={
            "cavityTemperatureSupported": "cloud.smarthq.type.parameter.required",
            "cavityFahrenheitMinimum": 170,
            "cavityFahrenheitMaximum": 550,
        },
    )
    hass, entry = make_hass({RANGE_ID: [bake]}, names={RANGE_ID: "Range"})
    names = [e._attr_name for e in run_platform(select_setup, hass, entry)]
    names += [e._attr_name for e in run_platform(button_setup, hass, entry)]
    assert "Cook Mode" in names
    assert "Start Cooking" in names
    assert not [n for n in names if n and n.startswith("Range")]
