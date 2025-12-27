"""Button entities for Wildlife Cam."""

from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import WildlifeCamApi
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    api: WildlifeCamApi = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            WildlifeCamWakeButton(api, entry),
        ]
    )


class WildlifeCamWakeButton(ButtonEntity):
    """Wake button for the camera."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:power"

    def __init__(self, api: WildlifeCamApi, entry: ConfigEntry) -> None:
        self._api = api
        self._attr_unique_id = f"{entry.entry_id}_wake"
        self._entry_id = entry.entry_id
        self._entry_title = entry.title
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="WILDLIFE CAM",
        )

    @property
    def name(self) -> str:
        return "Wake and download"

    async def async_press(self) -> None:
        _LOGGER.debug(
            "Wake button pressed for %s (%s): %s",
            self._entry_title,
            self._entry_id,
            self._api.debug_context(),
        )
        await self._api.async_wake()
