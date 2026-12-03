"""Config flow for AirPlay Sensor."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
import probatio

from .const import (
    CONF_DEVICE_ID,
    CONF_IDENTIFIER,
    CONF_MODEL,
    CONF_NAME,
    CONF_SERVICE_NAME,
    DISCOVERY_TIMEOUT,
    DOMAIN,
)
from .discovery import async_discover
from .protocol import (
    Receiver,
    ResolutionError,
    format_mac,
    receiver_from_properties,
    select_receiver,
)


def entry_data(receiver: Receiver, identifier: str) -> dict[str, Any]:
    """Config entry data for a resolved receiver."""
    return {
        CONF_IDENTIFIER: identifier,
        CONF_NAME: receiver.name,
        CONF_SERVICE_NAME: receiver.service_name,
        CONF_DEVICE_ID: receiver.device_id,
        CONF_MODEL: receiver.model,
    }


def _label(receiver: Receiver) -> str:
    details = [
        detail
        for detail in (
            receiver.model,
            receiver.addresses[0] if receiver.addresses else None,
            format_mac(receiver.device_id) if receiver.device_id else None,
        )
        if detail
    ]
    return f"{receiver.name} ({', '.join(details)})" if details else receiver.name


@callback
def async_migrate_identity(
    hass: HomeAssistant, entry_id: str, old: str, new: str
) -> None:
    """Move the registry identity so a re-pointed entry keeps its entity."""
    ent_reg = er.async_get(hass)
    if entity_id := ent_reg.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{old}_playing"
    ):
        ent_reg.async_update_entity(entity_id, new_unique_id=f"{new}_playing")
    dev_reg = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(dev_reg, entry_id):
        if (DOMAIN, old) in device.identifiers:
            dev_reg.async_update_device(device.id, new_identifiers={(DOMAIN, new)})


class AirPlaySensorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add one AirPlay receiver per config entry."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        """Initialize flow state."""
        self._discovered: Receiver | None = None

    # Shared helpers -----------------------------------------------------

    def _schema(
        self, receivers: list[Receiver], exclude: set[str], default: str | None
    ) -> probatio.Schema:
        options: dict[str, SelectOptionDict] = {}
        for receiver in receivers:
            if receiver.supported and receiver.unique_id not in exclude:
                options.setdefault(
                    receiver.unique_id,
                    SelectOptionDict(
                        value=receiver.service_name, label=_label(receiver)
                    ),
                )
        key = (
            probatio.Required(CONF_IDENTIFIER, default=default)
            if default
            else probatio.Required(CONF_IDENTIFIER)
        )
        return probatio.Schema(
            {
                key: SelectSelector(
                    SelectSelectorConfig(
                        options=list(options.values()),
                        custom_value=True,
                        mode=SelectSelectorMode.DROPDOWN,
                        sort=True,
                    )
                )
            }
        )

    @staticmethod
    def _placeholders(receivers: list[Receiver]) -> dict[str, str]:
        supported = {r.unique_id for r in receivers if r.supported}
        return {"count": str(len(supported))}

    # User-initiated -----------------------------------------------------

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick a discovered receiver or type its name, MAC, or IP address."""
        errors: dict[str, str] = {}
        receivers = await async_discover(self.hass, DISCOVERY_TIMEOUT)
        configured = {
            uid for uid in self._async_current_ids(include_ignore=False) if uid
        }
        if user_input is not None:
            identifier = str(user_input[CONF_IDENTIFIER]).strip()
            try:
                receiver = select_receiver(receivers, identifier)
            except ResolutionError as err:
                errors[CONF_IDENTIFIER] = err.reason
            else:
                if receiver.unique_id in configured:
                    errors[CONF_IDENTIFIER] = "already_configured"
                else:
                    await self.async_set_unique_id(
                        receiver.unique_id, raise_on_progress=False
                    )
                    return self.async_create_entry(
                        title=receiver.name, data=entry_data(receiver, identifier)
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=self._schema(
                receivers,
                configured,
                str(user_input[CONF_IDENTIFIER]) if user_input else None,
            ),
            errors=errors,
            description_placeholders=self._placeholders(receivers),
        )

    # Zeroconf discovery -------------------------------------------------

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Offer a receiver Home Assistant discovered on the network."""
        receiver = receiver_from_properties(
            discovery_info.name,
            {str(k): v for k, v in discovery_info.properties.items()},
            [str(address) for address in discovery_info.ip_addresses],
        )
        if not receiver.supported:
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(receiver.unique_id)
        self._abort_if_unique_id_configured()
        self._discovered = receiver
        self.context["title_placeholders"] = {"name": receiver.name}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding a discovered receiver."""
        receiver = self._discovered
        assert receiver is not None
        if user_input is not None:
            return self.async_create_entry(
                title=receiver.name, data=entry_data(receiver, receiver.service_name)
            )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={
                "name": receiver.name,
                "model": receiver.model or "unknown model",
            },
        )

    # Reconfigure --------------------------------------------------------

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Point an existing sensor at a receiver, keeping its entity."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        receivers = await async_discover(self.hass, DISCOVERY_TIMEOUT)
        if user_input is not None:
            identifier = str(user_input[CONF_IDENTIFIER]).strip()
            try:
                receiver = select_receiver(receivers, identifier)
            except ResolutionError as err:
                errors[CONF_IDENTIFIER] = err.reason
            else:
                errors = self._check_rebind(entry, receiver)
                if not errors:
                    return self._finish_reconfigure(entry, receiver, identifier)
        others = self._async_current_ids(include_ignore=False) - {entry.unique_id}
        current = next(
            (r.service_name for r in receivers if r.unique_id == entry.unique_id),
            None,
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self._schema(
                receivers,
                {uid for uid in others if uid is not None},
                str(user_input[CONF_IDENTIFIER]) if user_input else current,
            ),
            errors=errors,
            description_placeholders={
                **self._placeholders(receivers),
                "name": entry.title,
            },
        )

    def _check_rebind(self, entry: ConfigEntry, receiver: Receiver) -> dict[str, str]:
        if receiver.unique_id == entry.unique_id:
            return {}
        other = self.hass.config_entries.async_entry_for_domain_unique_id(
            DOMAIN, receiver.unique_id
        )
        return {CONF_IDENTIFIER: "already_configured"} if other else {}

    def _finish_reconfigure(
        self, entry: ConfigEntry, receiver: Receiver, identifier: str
    ) -> ConfigFlowResult:
        assert entry.unique_id is not None
        if receiver.unique_id != entry.unique_id:
            async_migrate_identity(
                self.hass, entry.entry_id, entry.unique_id, receiver.unique_id
            )
        # Keep a title the user chose; follow the receiver name otherwise.
        title = (
            receiver.name if entry.title == entry.data.get(CONF_NAME) else entry.title
        )
        return self.async_update_reload_and_abort(
            entry,
            unique_id=receiver.unique_id,
            title=title,
            data=entry_data(receiver, identifier),
        )
