"""Wildlife Cam integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import async_get_integration

from .api import WildlifeCamApi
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
    DEFAULT_WIFI_BACKEND,
    DEFAULT_WIFI_PRECONNECT_BLE,
    DEFAULT_WIFI_PRECONNECT_COMMAND,
    DEFAULT_WIFI_USE_SUDO,
    DEFAULT_TIMEOUT,
    DEFAULT_WAKE_PATH,
    DOMAIN,
    PLATFORMS,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the Wildlife Cam integration."""
    await _async_preload_platform(hass, "media_source")

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Wildlife Cam from a config entry."""
    await _async_preload_platform(hass, "media_source")
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    session = async_get_clientsession(hass)
    wake_path = entry.options.get(
        CONF_WAKE_PATH, entry.data.get(CONF_WAKE_PATH, DEFAULT_WAKE_PATH)
    )
    timeout = entry.options.get(CONF_TIMEOUT, entry.data.get(CONF_TIMEOUT, DEFAULT_TIMEOUT))
    ble_address = entry.options.get(CONF_BLE_ADDRESS, entry.data.get(CONF_BLE_ADDRESS))
    ble_service_uuid = entry.options.get(
        CONF_BLE_SERVICE_UUID,
        entry.data.get(CONF_BLE_SERVICE_UUID, DEFAULT_BLE_SERVICE_UUID),
    )
    ble_char_uuid = entry.options.get(
        CONF_BLE_CHAR_UUID,
        entry.data.get(CONF_BLE_CHAR_UUID, DEFAULT_BLE_CHAR_UUID),
    )
    ble_command = entry.options.get(
        CONF_BLE_COMMAND, entry.data.get(CONF_BLE_COMMAND, DEFAULT_BLE_COMMAND)
    )
    wifi_ssid = entry.options.get(CONF_WIFI_SSID, entry.data.get(CONF_WIFI_SSID))
    wifi_password = entry.options.get(
        CONF_WIFI_PASSWORD, entry.data.get(CONF_WIFI_PASSWORD)
    )
    wifi_interface = entry.options.get(
        CONF_WIFI_INTERFACE, entry.data.get(CONF_WIFI_INTERFACE)
    )
    wifi_backend = entry.options.get(
        CONF_WIFI_BACKEND, entry.data.get(CONF_WIFI_BACKEND, DEFAULT_WIFI_BACKEND)
    )
    wifi_use_sudo = entry.options.get(
        CONF_WIFI_USE_SUDO, entry.data.get(CONF_WIFI_USE_SUDO, DEFAULT_WIFI_USE_SUDO)
    )
    wifi_preconnect_ble = entry.options.get(
        CONF_WIFI_PRECONNECT_BLE,
        entry.data.get(CONF_WIFI_PRECONNECT_BLE, DEFAULT_WIFI_PRECONNECT_BLE),
    )
    wifi_preconnect_command = entry.options.get(
        CONF_WIFI_PRECONNECT_COMMAND,
        entry.data.get(CONF_WIFI_PRECONNECT_COMMAND, DEFAULT_WIFI_PRECONNECT_COMMAND),
    )
    api = WildlifeCamApi(
        session,
        host=entry.data.get(CONF_HOST, DEFAULT_HOST),
        port=entry.data[CONF_PORT],
        wake_path=wake_path,
        hass=hass,
        entry_id=entry.entry_id,
        ble_address=ble_address,
        ble_service_uuid=ble_service_uuid,
        ble_char_uuid=ble_char_uuid,
        ble_command=ble_command,
        wifi_ssid=wifi_ssid,
        wifi_password=wifi_password,
        wifi_interface=wifi_interface,
        wifi_backend=wifi_backend,
        wifi_use_sudo=wifi_use_sudo,
        wifi_preconnect_ble=wifi_preconnect_ble,
        wifi_preconnect_command=wifi_preconnect_command,
        timeout=timeout,
    )

    data = hass.data.setdefault(DOMAIN, {})
    data[entry.entry_id] = api

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


async def _async_preload_platform(hass: HomeAssistant, platform: str) -> None:
    try:
        integration = await async_get_integration(hass, DOMAIN)
    except Exception as err:
        _LOGGER.debug("Unable to load integration for %s: %s", platform, err)
        return

    try:
        await hass.async_add_import_executor_job(integration.get_platform, platform)
    except Exception as err:
        _LOGGER.debug("Preloading %s platform failed: %s", platform, err)


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
