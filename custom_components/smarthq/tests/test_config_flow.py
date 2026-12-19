"""The OAuth config flow (sign-in and reauthentication) and the options flow."""

import asyncio
from unittest.mock import MagicMock, patch

from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER

from custom_components.smarthq.config_flow import OAuth2FlowHandler, SmartHQOptionsFlowHandler
from custom_components.smarthq.const import (
    DEFAULT_OPTIONS,
    DOMAIN,
    OPTION_CONVERSATION_AGENT,
    OPTION_SHOW_ALT_TEMPS,
)

TOKEN = {"token": {"access_token": "new-token"}, "auth_implementation": DOMAIN}


def _flow(source: str) -> OAuth2FlowHandler:
    flow = OAuth2FlowHandler()
    flow.hass = MagicMock()
    flow.context = {"source": source}
    return flow


def test_flow_handles_the_smarthq_domain():
    assert OAuth2FlowHandler.DOMAIN == DOMAIN
    assert OAuth2FlowHandler.VERSION == 1
    assert OAuth2FlowHandler().logger.name == "custom_components.smarthq.config_flow"


def test_sign_in_creates_the_entry_with_default_options():
    flow = _flow(SOURCE_USER)
    with patch.object(flow, "async_create_entry", return_value={"type": "create_entry"}) as create:
        asyncio.run(flow.async_oauth_create_entry(TOKEN))
    create.assert_called_once_with(title="SmartHQ", data=TOKEN, options=DEFAULT_OPTIONS)


def test_reauth_confirms_then_updates_the_existing_entry():
    flow = _flow(SOURCE_REAUTH)
    with patch.object(flow, "async_show_form", return_value={"type": "form"}) as form:
        asyncio.run(flow.async_step_reauth({}))
    form.assert_called_once_with(step_id="reauth_confirm")

    existing = MagicMock()
    with patch.object(flow, "_get_reauth_entry", return_value=existing), \
            patch.object(flow, "async_update_reload_and_abort",
                         return_value={"type": "abort", "reason": "reauth_successful"}) as update, \
            patch.object(flow, "async_create_entry") as create:
        result = asyncio.run(flow.async_oauth_create_entry(TOKEN))
    update.assert_called_once_with(existing, data_updates=TOKEN)
    create.assert_not_called()  # no second entry
    assert result["reason"] == "reauth_successful"


def test_options_flow_saves_the_choices():
    flow = SmartHQOptionsFlowHandler(MagicMock(options={}))
    flow.hass = MagicMock()
    with patch.object(flow, "async_create_entry", return_value={"type": "create_entry"}) as create:
        asyncio.run(flow.async_step_init({OPTION_SHOW_ALT_TEMPS: True}))
    # No conversation agent chosen: saved as empty rather than left out.
    create.assert_called_once_with(title="", data={OPTION_SHOW_ALT_TEMPS: True, OPTION_CONVERSATION_AGENT: ""})


def test_options_form_preselects_the_only_conversation_agent():
    flow = SmartHQOptionsFlowHandler(MagicMock(options={}))
    flow.hass = MagicMock()
    with patch("custom_components.smarthq.llm_messaging.async_list_conversation_agents",
               return_value=["conversation.home_assistant"]), \
            patch.object(flow, "async_show_form", return_value={"type": "form"}) as form:
        asyncio.run(flow.async_step_init())
    assert form.call_args.kwargs["step_id"] == "init"
    defaults = {str(key): key.default() for key in form.call_args.kwargs["data_schema"].schema
                if callable(getattr(key, "default", None))}
    assert defaults[OPTION_CONVERSATION_AGENT] == "conversation.home_assistant"
    assert defaults[OPTION_SHOW_ALT_TEMPS] == DEFAULT_OPTIONS[OPTION_SHOW_ALT_TEMPS]
