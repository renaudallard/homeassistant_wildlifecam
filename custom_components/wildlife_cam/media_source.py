"""Media source for Wildlife Cam."""

from __future__ import annotations

import mimetypes
from typing import Iterable

from homeassistant.components.media_player.const import MediaClass, MEDIA_TYPE_IMAGE, MEDIA_TYPE_VIDEO
from homeassistant.components.media_source import (
    BrowseMedia,
    MediaSource,
    MediaSourceError,
    MediaSourceItem,
    PlayMedia,
    generate_media_source_id,
)
from homeassistant.core import HomeAssistant

from .api import MediaFile, WildlifeCamApi
from .const import DOMAIN

PHOTO_DIR = "photos"
VIDEO_DIR = "videos"


class WildlifeCamMediaSource(MediaSource):
    """Provide media browsing for Wildlife Cam."""

    name = "Wildlife Cam"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMedia:
        identifier = item.identifier or ""
        parts = [part for part in identifier.split("/") if part]

        if not parts:
            return self._build_root()

        entry_id = parts[0]
        api = self._get_api(entry_id)
        if api is None:
            raise MediaSourceError("Unknown camera entry")

        if len(parts) == 1:
            return self._build_device_root(entry_id)

        if len(parts) == 2 and parts[1] == PHOTO_DIR:
            files = await api.async_list_photos()
            return self._build_media_listing(entry_id, PHOTO_DIR, files)

        if len(parts) == 2 and parts[1] == VIDEO_DIR:
            files = await api.async_list_videos()
            return self._build_media_listing(entry_id, VIDEO_DIR, files)

        raise MediaSourceError("Invalid media path")

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        identifier = item.identifier or ""
        parts = [part for part in identifier.split("/") if part]
        if len(parts) < 3:
            raise MediaSourceError("Invalid media path")

        entry_id = parts[0]
        api = self._get_api(entry_id)
        if api is None:
            raise MediaSourceError("Unknown camera entry")

        href = "/" + "/".join(parts[2:])
        url = api.build_media_url(href)
        mime_type, _ = mimetypes.guess_type(url)
        return PlayMedia(url=url, mime_type=mime_type or _fallback_mime(parts[1]))

    def _get_api(self, entry_id: str) -> WildlifeCamApi | None:
        return self.hass.data.get(DOMAIN, {}).get(entry_id)

    def _build_root(self) -> BrowseMedia:
        entries = self.hass.config_entries.async_entries(DOMAIN)
        children = [self._browse_entry(entry) for entry in entries]
        return BrowseMedia(
            domain=DOMAIN,
            identifier=None,
            media_content_id=generate_media_source_id(DOMAIN, ""),
            media_content_type="directory",
            media_class=MediaClass.DIRECTORY,
            title="Wildlife Cam",
            can_play=False,
            can_expand=True,
            children=children,
        )

    def _browse_entry(self, entry) -> BrowseMedia:
        identifier = entry.entry_id
        return BrowseMedia(
            domain=DOMAIN,
            identifier=identifier,
            media_content_id=generate_media_source_id(DOMAIN, identifier),
            media_content_type="directory",
            media_class=MediaClass.DIRECTORY,
            title=entry.title,
            can_play=False,
            can_expand=True,
        )

    def _build_device_root(self, entry_id: str) -> BrowseMedia:
        children = [
            self._browse_dir(entry_id, PHOTO_DIR, "Photos"),
            self._browse_dir(entry_id, VIDEO_DIR, "Videos"),
        ]
        return BrowseMedia(
            domain=DOMAIN,
            identifier=entry_id,
            media_content_id=generate_media_source_id(DOMAIN, entry_id),
            media_content_type="directory",
            media_class=MediaClass.DIRECTORY,
            title="Media",
            can_play=False,
            can_expand=True,
            children=children,
        )

    def _browse_dir(self, entry_id: str, media_dir: str, title: str) -> BrowseMedia:
        identifier = f"{entry_id}/{media_dir}"
        return BrowseMedia(
            domain=DOMAIN,
            identifier=identifier,
            media_content_id=generate_media_source_id(DOMAIN, identifier),
            media_content_type="directory",
            media_class=MediaClass.DIRECTORY,
            title=title,
            can_play=False,
            can_expand=True,
        )

    def _build_media_listing(
        self, entry_id: str, media_dir: str, files: Iterable[MediaFile]
    ) -> BrowseMedia:
        children = [self._browse_file(entry_id, media_dir, file) for file in files]
        identifier = f"{entry_id}/{media_dir}"
        return BrowseMedia(
            domain=DOMAIN,
            identifier=identifier,
            media_content_id=generate_media_source_id(DOMAIN, identifier),
            media_content_type="directory",
            media_class=MediaClass.DIRECTORY,
            title="Photos" if media_dir == PHOTO_DIR else "Videos",
            can_play=False,
            can_expand=True,
            children=children,
        )

    def _browse_file(self, entry_id: str, media_dir: str, file: MediaFile) -> BrowseMedia:
        identifier = f"{entry_id}/{media_dir}/{file.href.lstrip('/')}"
        media_content_id = generate_media_source_id(DOMAIN, identifier)

        api = self._get_api(entry_id)
        thumbnail = None
        if api is not None:
            thumbnail = api.build_thumbnail_url(file.href)

        media_class = MediaClass.IMAGE if file.media_type == "image" else MediaClass.VIDEO
        media_type = MEDIA_TYPE_IMAGE if file.media_type == "image" else MEDIA_TYPE_VIDEO

        return BrowseMedia(
            domain=DOMAIN,
            identifier=identifier,
            media_content_id=media_content_id,
            media_content_type=media_type,
            media_class=media_class,
            title=file.name,
            can_play=True,
            can_expand=False,
            thumbnail=thumbnail,
        )


def _fallback_mime(media_dir: str) -> str:
    if media_dir == PHOTO_DIR:
        return "image/jpeg"
    return "video/mp4"


async def async_get_media_source(hass: HomeAssistant) -> WildlifeCamMediaSource:
    """Set up the wildlife cam media source."""
    return WildlifeCamMediaSource(hass)
