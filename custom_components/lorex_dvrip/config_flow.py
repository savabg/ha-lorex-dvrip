"""Config flow. One login attempt per submit: Lorex locks the account after a few bad ones."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .camera_api import DeviceInfo, LorexCamera
from .const import CONF_STEP, DEFAULT_PORT, DEFAULT_STEP, DEFAULT_USERNAME, DOMAIN
from .dvrip import DVRIPAuthError, DVRIPClient, DVRIPError

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


async def _validate(data: Mapping[str, Any]) -> DeviceInfo:
    client = DVRIPClient(data[CONF_HOST], data[CONF_PORT], data[CONF_USERNAME], data[CONF_PASSWORD])
    await client.connect()
    try:
        return await LorexCamera(client).device_info()
    finally:
        await client.close()


async def _try(data: Mapping[str, Any], errors: dict[str, str]) -> DeviceInfo | None:
    try:
        return await _validate(data)
    except DVRIPAuthError:
        errors["base"] = "invalid_auth"
    except DVRIPError:
        errors["base"] = "cannot_connect"
    return None


class LorexDvripConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_PORT] = int(user_input[CONF_PORT])
            self._async_abort_entries_match({CONF_HOST: user_input[CONF_HOST]})
            if (info := await _try(user_input, errors)) is not None:
                await self.async_set_unique_id(info.serial)
                self._abort_if_unique_id_configured(updates={CONF_HOST: user_input[CONF_HOST]})
                return self.async_create_entry(title=f"{info.vendor} {info.model}", data=user_input)
        defaults = user_input or {}
        schema = vol.Schema({
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, vol.UNDEFINED)): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.Coerce(int),
            vol.Required(CONF_USERNAME, default=defaults.get(CONF_USERNAME, DEFAULT_USERNAME)): str,
            vol.Required(CONF_PASSWORD): PASSWORD,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**entry.data, **user_input}
            if (info := await _try(data, errors)) is not None:
                await self.async_set_unique_id(info.serial)
                self._abort_if_unique_id_mismatch(reason="wrong_camera")
                return self.async_update_reload_and_abort(entry, data=data)
        schema = vol.Schema({
            vol.Required(CONF_USERNAME, default=entry.data[CONF_USERNAME]): str,
            vol.Required(CONF_PASSWORD): PASSWORD,
        })
        return self.async_show_form(step_id="reauth_confirm", data_schema=schema, errors=errors,
                                    description_placeholders={"host": entry.data[CONF_HOST]})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        return LorexOptionsFlow()


class LorexOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        schema = vol.Schema({
            vol.Required(CONF_STEP, default=self.config_entry.options.get(CONF_STEP, DEFAULT_STEP)):
                NumberSelector(NumberSelectorConfig(min=0.01, max=0.3, step=0.01, mode=NumberSelectorMode.BOX)),
        })
        return self.async_show_form(step_id="init", data_schema=schema)
