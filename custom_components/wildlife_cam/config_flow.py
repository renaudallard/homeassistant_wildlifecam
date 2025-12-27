"""Config flow for Wildlife Cam."""

from __future__ import annotations

import asyncio
import re
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components import bluetooth
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.helpers import selector

from .const import (
    CONF_BLE_ADDRESS,
    CONF_BLE_CHAR_UUID,
    CONF_BLE_COMMAND,
    CONF_BLE_SERVICE_UUID,
    CONF_TIMEOUT,
    CONF_WAKE_PATH,
    CONF_WIFI_BACKEND,
    CONF_WIFI_INTERFACE,
    CONF_WIFI_PASSWORD,
    CONF_WIFI_PRECONNECT_BLE,
    CONF_WIFI_PRECONNECT_COMMAND,
    CONF_WIFI_SSID,
    CONF_WIFI_USE_SUDO,
    DEFAULT_BLE_CHAR_UUID,
    DEFAULT_BLE_COMMAND,
    DEFAULT_BLE_SERVICE_UUID,
    DEFAULT_HOST,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DEFAULT_TIMEOUT,
    DEFAULT_WAKE_PATH,
    DEFAULT_WIFI_BACKEND,
    DEFAULT_WIFI_PASSWORD,
    DEFAULT_WIFI_PRECONNECT_BLE,
    DEFAULT_WIFI_PRECONNECT_COMMAND,
    DEFAULT_WIFI_USE_SUDO,
    DOMAIN,
)


class WildlifeCamConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Wildlife Cam."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered_ble_address: str = ""

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(
            step_id="user", menu_options=["manual", "scan_bluetooth"]
        )

    async def async_step_manual(self, user_input=None):
        if user_input is None:
            return self.async_show_form(
                step_id="manual", data_schema=self._build_manual_schema()
            )

        host = (user_input.get(CONF_HOST) or "").strip() or DEFAULT_HOST
        ble_address = _normalize_ble_address(user_input.get(CONF_BLE_ADDRESS, ""))
        unique_id = host
        if host.lower() == "auto":
            wifi_ssid = user_input.get(CONF_WIFI_SSID, "").strip()
            if ble_address:
                unique_id = ble_address
            elif wifi_ssid:
                unique_id = f"ssid:{wifi_ssid}"
            else:
                unique_id = "auto"
        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()

        data = {
            CONF_HOST: host,
            CONF_PORT: user_input.get(CONF_PORT, DEFAULT_PORT),
            CONF_WAKE_PATH: DEFAULT_WAKE_PATH,
            CONF_TIMEOUT: DEFAULT_TIMEOUT,
        }
        if ble_address:
            data[CONF_BLE_ADDRESS] = ble_address
        wifi_ssid = user_input.get(CONF_WIFI_SSID, "").strip()
        if wifi_ssid:
            data[CONF_WIFI_SSID] = wifi_ssid
        wifi_password = user_input.get(CONF_WIFI_PASSWORD, "")
        if wifi_password:
            data[CONF_WIFI_PASSWORD] = wifi_password
        wifi_interface = user_input.get(CONF_WIFI_INTERFACE, "").strip()
        if wifi_interface:
            data[CONF_WIFI_INTERFACE] = wifi_interface
        wifi_backend = user_input.get(CONF_WIFI_BACKEND, DEFAULT_WIFI_BACKEND)
        if wifi_backend and wifi_backend != DEFAULT_WIFI_BACKEND:
            data[CONF_WIFI_BACKEND] = wifi_backend
        wifi_use_sudo = user_input.get(CONF_WIFI_USE_SUDO, DEFAULT_WIFI_USE_SUDO)
        if wifi_use_sudo:
            data[CONF_WIFI_USE_SUDO] = True
        wifi_preconnect_ble = user_input.get(
            CONF_WIFI_PRECONNECT_BLE, DEFAULT_WIFI_PRECONNECT_BLE
        )
        if wifi_preconnect_ble:
            data[CONF_WIFI_PRECONNECT_BLE] = True
        wifi_preconnect_command = user_input.get(
            CONF_WIFI_PRECONNECT_COMMAND, DEFAULT_WIFI_PRECONNECT_COMMAND
        )
        if (
            wifi_preconnect_command
            and wifi_preconnect_command != DEFAULT_WIFI_PRECONNECT_COMMAND
        ):
            data[CONF_WIFI_PRECONNECT_COMMAND] = wifi_preconnect_command
        title = user_input.get(CONF_NAME) or host
        return self.async_create_entry(title=title, data=data)

    async def async_step_scan_bluetooth(self, user_input=None):
        if user_input is None or CONF_BLE_ADDRESS not in user_input:
            options = await self._async_scan_ble_options()
            if not options:
                if (
                    bluetooth.async_scanner_count(self.hass, connectable=True) == 0
                    and bluetooth.async_scanner_count(self.hass, connectable=False) == 0
                ):
                    return self.async_show_form(
                        step_id="scan_bluetooth",
                        data_schema=vol.Schema({}),
                        errors={"base": "no_scanner"},
                    )
                return self.async_show_form(
                    step_id="scan_bluetooth",
                    data_schema=vol.Schema({}),
                    errors={"base": "no_devices_found"},
                )
            return self.async_show_form(
                step_id="scan_bluetooth",
                data_schema=vol.Schema(
                    {
                        vol.Required(CONF_BLE_ADDRESS): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=options,
                                mode=selector.SelectSelectorMode.DROPDOWN,
                            )
                        )
                    }
                ),
            )

        self._discovered_ble_address = _extract_ble_address(
            user_input[CONF_BLE_ADDRESS]
        )
        return await self.async_step_manual()

    @staticmethod
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        return WildlifeCamOptionsFlowHandler(config_entry)

    def _build_manual_schema(self) -> vol.Schema:
        ble_default = self._discovered_ble_address or ""
        return vol.Schema(
            {
                vol.Required(CONF_HOST, default=DEFAULT_HOST): str,
                vol.Optional(CONF_PORT, default=DEFAULT_PORT): int,
                vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
                vol.Optional(CONF_BLE_ADDRESS, default=ble_default): str,
                vol.Optional(CONF_WIFI_SSID, default=""): str,
                vol.Optional(
                    CONF_WIFI_PASSWORD,
                    default=DEFAULT_WIFI_PASSWORD,
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                ),
                vol.Optional(CONF_WIFI_INTERFACE, default=""): str,
                vol.Optional(
                    CONF_WIFI_BACKEND,
                    default=DEFAULT_WIFI_BACKEND,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(
                                value="auto", label="Auto (nmcli, iwctl, wpa_cli)"
                            ),
                            selector.SelectOptionDict(value="nmcli", label="nmcli"),
                            selector.SelectOptionDict(value="iwctl", label="iwctl"),
                            selector.SelectOptionDict(value="wpa_cli", label="wpa_cli"),
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_WIFI_USE_SUDO,
                    default=DEFAULT_WIFI_USE_SUDO,
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_WIFI_PRECONNECT_BLE,
                    default=DEFAULT_WIFI_PRECONNECT_BLE,
                ): selector.BooleanSelector(),
                vol.Optional(
                    CONF_WIFI_PRECONNECT_COMMAND,
                    default=DEFAULT_WIFI_PRECONNECT_COMMAND,
                ): str,
            }
        )

    async def _async_scan_ble_options(self) -> list[str]:
        seen: dict[str, str] = {}
        for info in bluetooth.async_discovered_service_info(
            self.hass, connectable=True
        ):
            _collect_ble_info(info, seen)
        for info in bluetooth.async_discovered_service_info(
            self.hass, connectable=False
        ):
            _collect_ble_info(info, seen)

        def _callback(info, _change) -> None:
            _collect_ble_info(info, seen)

        unload_non_connectable = bluetooth.async_register_callback(
            self.hass,
            _callback,
            {"connectable": False},
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
        unload_connectable = bluetooth.async_register_callback(
            self.hass,
            _callback,
            None,
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
        try:
            await asyncio.sleep(15)
        finally:
            unload_non_connectable()
            unload_connectable()

        return _ble_options_from_seen(seen)


def _collect_ble_info(info, seen: dict[str, str]) -> None:
    address = getattr(info, "address", None)
    if not address or address in seen:
        return
    name = getattr(info, "name", None) or "Unknown"
    seen[address] = name


def _ble_options_from_seen(
    seen_map: dict[str, str],
) -> list[selector.SelectOptionDict]:
    options: list[selector.SelectOptionDict] = []
    for address, name in seen_map.items():
        label = f"{name} ({address})"
        options.append(selector.SelectOptionDict(value=address, label=label))
    options.sort(key=lambda option: option["label"].lower())
    return options


_BLE_ADDRESS_RE = re.compile(r"([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$")


def _extract_ble_address(value: str) -> str:
    candidate = value.strip()
    if _BLE_ADDRESS_RE.match(candidate):
        return _normalize_ble_address(candidate)
    if "(" in candidate and candidate.endswith(")"):
        inner = candidate[candidate.rfind("(") + 1 : -1].strip()
        if _BLE_ADDRESS_RE.match(inner):
            return _normalize_ble_address(inner)
    return _normalize_ble_address(candidate)


def _normalize_ble_address(value: str) -> str:
    cleaned = value.strip().replace("-", ":").upper()
    return cleaned


class WildlifeCamOptionsFlowHandler(config_entries.OptionsFlow):
    """Options flow for Wildlife Cam."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._entry = config_entry
        self._options_ble_address: str = ""

    async def async_step_init(self, user_input=None):
        return self.async_show_menu(
            step_id="init", menu_options=["manual", "scan_bluetooth"]
        )

    async def async_step_manual(self, user_input=None):
        if user_input is None:
            return self.async_show_form(
                step_id="manual",
                data_schema=vol.Schema(
                    {
                        vol.Optional(
                            CONF_WAKE_PATH,
                            default=self._entry.options.get(
                                CONF_WAKE_PATH,
                                self._entry.data.get(CONF_WAKE_PATH, DEFAULT_WAKE_PATH),
                            ),
                        ): str,
                        vol.Optional(
                            CONF_TIMEOUT,
                            default=self._entry.options.get(
                                CONF_TIMEOUT,
                                self._entry.data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT),
                            ),
                        ): int,
                        vol.Optional(
                            CONF_BLE_ADDRESS,
                            default=self._entry.options.get(
                                CONF_BLE_ADDRESS,
                                self._entry.data.get(
                                    CONF_BLE_ADDRESS, self._options_ble_address
                                ),
                            ),
                        ): str,
                        vol.Optional(
                            CONF_BLE_SERVICE_UUID,
                            default=self._entry.options.get(
                                CONF_BLE_SERVICE_UUID,
                                self._entry.data.get(
                                    CONF_BLE_SERVICE_UUID, DEFAULT_BLE_SERVICE_UUID
                                ),
                            ),
                        ): str,
                        vol.Optional(
                            CONF_BLE_CHAR_UUID,
                            default=self._entry.options.get(
                                CONF_BLE_CHAR_UUID,
                                self._entry.data.get(CONF_BLE_CHAR_UUID, DEFAULT_BLE_CHAR_UUID),
                            ),
                        ): str,
                        vol.Optional(
                            CONF_BLE_COMMAND,
                            default=self._entry.options.get(
                                CONF_BLE_COMMAND,
                                self._entry.data.get(CONF_BLE_COMMAND, DEFAULT_BLE_COMMAND),
                            ),
                        ): str,
                        vol.Optional(
                            CONF_WIFI_SSID,
                            default=self._entry.options.get(
                                CONF_WIFI_SSID, self._entry.data.get(CONF_WIFI_SSID, "")
                            ),
                        ): str,
                        vol.Optional(
                            CONF_WIFI_PASSWORD,
                            default=self._entry.options.get(
                                CONF_WIFI_PASSWORD,
                                self._entry.data.get(
                                    CONF_WIFI_PASSWORD, DEFAULT_WIFI_PASSWORD
                                ),
                            ),
                        ): selector.TextSelector(
                            selector.TextSelectorConfig(
                                type=selector.TextSelectorType.PASSWORD
                            )
                        ),
                        vol.Optional(
                            CONF_WIFI_INTERFACE,
                            default=self._entry.options.get(
                                CONF_WIFI_INTERFACE,
                                self._entry.data.get(CONF_WIFI_INTERFACE, ""),
                            ),
                        ): str,
                        vol.Optional(
                            CONF_WIFI_BACKEND,
                            default=self._entry.options.get(
                                CONF_WIFI_BACKEND,
                                self._entry.data.get(
                                    CONF_WIFI_BACKEND, DEFAULT_WIFI_BACKEND
                                ),
                            ),
                        ): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=[
                                    selector.SelectOptionDict(
                                        value="auto", label="Auto (nmcli, iwctl, wpa_cli)"
                                    ),
                                    selector.SelectOptionDict(value="nmcli", label="nmcli"),
                                    selector.SelectOptionDict(value="iwctl", label="iwctl"),
                                    selector.SelectOptionDict(value="wpa_cli", label="wpa_cli"),
                                ],
                                mode=selector.SelectSelectorMode.DROPDOWN,
                            )
                        ),
                        vol.Optional(
                            CONF_WIFI_USE_SUDO,
                            default=self._entry.options.get(
                                CONF_WIFI_USE_SUDO,
                                self._entry.data.get(
                                    CONF_WIFI_USE_SUDO,
                                    DEFAULT_WIFI_USE_SUDO,
                                ),
                            ),
                        ): selector.BooleanSelector(),
                        vol.Optional(
                            CONF_WIFI_PRECONNECT_BLE,
                            default=self._entry.options.get(
                                CONF_WIFI_PRECONNECT_BLE,
                                self._entry.data.get(
                                    CONF_WIFI_PRECONNECT_BLE,
                                    DEFAULT_WIFI_PRECONNECT_BLE,
                                ),
                            ),
                        ): selector.BooleanSelector(),
                        vol.Optional(
                            CONF_WIFI_PRECONNECT_COMMAND,
                            default=self._entry.options.get(
                                CONF_WIFI_PRECONNECT_COMMAND,
                                self._entry.data.get(
                                    CONF_WIFI_PRECONNECT_COMMAND,
                                    DEFAULT_WIFI_PRECONNECT_COMMAND,
                                ),
                            ),
                        ): str,
                    }
                ),
                description_placeholders={},
            )
        ble_address = _normalize_ble_address(user_input.get(CONF_BLE_ADDRESS, ""))
        if ble_address:
            user_input[CONF_BLE_ADDRESS] = ble_address
        else:
            user_input.pop(CONF_BLE_ADDRESS, None)
        return self.async_create_entry(title="", data=user_input)

    async def async_step_scan_bluetooth(self, user_input=None):
        if user_input is None or CONF_BLE_ADDRESS not in user_input:
            options = await self._async_scan_ble_options()
            if not options:
                if (
                    bluetooth.async_scanner_count(self.hass, connectable=True) == 0
                    and bluetooth.async_scanner_count(self.hass, connectable=False) == 0
                ):
                    return self.async_show_form(
                        step_id="scan_bluetooth",
                        data_schema=vol.Schema({}),
                        errors={"base": "no_scanner"},
                    )
                return self.async_show_form(
                    step_id="scan_bluetooth",
                    data_schema=vol.Schema({}),
                    errors={"base": "no_devices_found"},
                )
            return self.async_show_form(
                step_id="scan_bluetooth",
                data_schema=vol.Schema(
                    {
                        vol.Required(CONF_BLE_ADDRESS): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=options,
                                mode=selector.SelectSelectorMode.DROPDOWN,
                            )
                        )
                    }
                ),
            )

        self._options_ble_address = _extract_ble_address(
            user_input[CONF_BLE_ADDRESS]
        )
        return await self.async_step_manual()

    async def _async_scan_ble_options(self) -> list[str]:
        seen: dict[str, str] = {}
        for info in bluetooth.async_discovered_service_info(
            self.hass, connectable=True
        ):
            _collect_ble_info(info, seen)
        for info in bluetooth.async_discovered_service_info(
            self.hass, connectable=False
        ):
            _collect_ble_info(info, seen)

        def _callback(info, _change) -> None:
            _collect_ble_info(info, seen)

        unload_non_connectable = bluetooth.async_register_callback(
            self.hass,
            _callback,
            {"connectable": False},
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
        unload_connectable = bluetooth.async_register_callback(
            self.hass,
            _callback,
            None,
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
        try:
            await asyncio.sleep(15)
        finally:
            unload_non_connectable()
            unload_connectable()

        return _ble_options_from_seen(seen)
