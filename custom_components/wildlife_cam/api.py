"""API client for the Wildlife Cam device."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import logging
from pathlib import Path
import shutil
from typing import Iterable

import aiohttp
from homeassistant.components import bluetooth

# Python 3.11+ has asyncio.timeout, older versions need async_timeout
try:
    from asyncio import timeout as async_timeout
except ImportError:
    from async_timeout import timeout as async_timeout
from homeassistant.core import HomeAssistant

try:
    from bleak_retry_connector import (
        BleakClientWithServiceCache,
        BleakOutOfConnectionSlotsError,
        establish_connection,
    )
except ImportError:  # pragma: no cover - fallback for environments without HA deps
    from bleak import BleakClient as BleakClientWithServiceCache
    from bleak import BleakError as BleakOutOfConnectionSlotsError

    async def establish_connection(  # type: ignore[override]
        client_class,
        device,
        name,
        disconnected_callback=None,
        **kwargs,
    ):
        client = client_class(device, **kwargs)
        await client.connect()
        return client

try:
    from habluetooth.wrappers import HaBleakClientWrapper
except ImportError:  # pragma: no cover - fallback for environments without HA deps
    HaBleakClientWrapper = None

_BLEAK_CLIENT_CLASS = HaBleakClientWrapper or BleakClientWithServiceCache

from .const import (
    DEFAULT_BLE_CHAR_UUID,
    DEFAULT_BLE_COMMAND,
    DEFAULT_BLE_SERVICE_UUID,
    DEFAULT_AUTO_HOST,
    DEFAULT_TIMEOUT,
    DEFAULT_WIFI_BACKEND,
    DEFAULT_WIFI_PRECONNECT_COMMAND,
    DEFAULT_WIFI_USE_SUDO,
    WIFI_BACKENDS,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class MediaFile:
    """Represent a media file from the camera."""

    name: str
    href: str
    size: str
    time: str
    time_code: str
    media_type: str


class WildlifeCamApi:
    """Simple client to query the camera HTTP interface."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        wake_path: str | None,
        hass: HomeAssistant | None = None,
        entry_id: str | None = None,
        ble_address: str | None = None,
        ble_service_uuid: str | None = None,
        ble_char_uuid: str | None = None,
        ble_command: str | None = None,
        wifi_ssid: str | None = None,
        wifi_password: str | None = None,
        wifi_interface: str | None = None,
        wifi_backend: str | None = None,
        wifi_use_sudo: bool | None = None,
        wifi_preconnect_ble: bool | None = None,
        wifi_preconnect_command: str | None = None,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        self._session = session
        host = host.strip() if host else ""
        self._host = host if host else DEFAULT_AUTO_HOST
        self._port = port
        self._wake_path = wake_path
        self._timeout = timeout
        self._hass = hass
        self._entry_id = entry_id
        self._ble_address = _normalize_ble_address(ble_address)
        self._ble_service_uuid = ble_service_uuid or DEFAULT_BLE_SERVICE_UUID
        self._ble_char_uuid = ble_char_uuid or DEFAULT_BLE_CHAR_UUID
        self._ble_command = ble_command or DEFAULT_BLE_COMMAND
        self._wifi_ssid = wifi_ssid.strip() if wifi_ssid and wifi_ssid.strip() else None
        self._wifi_password = wifi_password or ""
        self._wifi_interface = (
            wifi_interface.strip() if wifi_interface and wifi_interface.strip() else None
        )
        self._wifi_backend = (wifi_backend or DEFAULT_WIFI_BACKEND).strip().lower()
        self._wifi_use_sudo = wifi_use_sudo if wifi_use_sudo is not None else DEFAULT_WIFI_USE_SUDO
        self._wifi_preconnect_ble = bool(wifi_preconnect_ble)
        self._wifi_preconnect_command = wifi_preconnect_command or DEFAULT_WIFI_PRECONNECT_COMMAND
        self._download_lock = asyncio.Lock()

    @property
    def base_url(self) -> str:
        host = self._resolve_host()
        if self._port in (0, 80):
            return f"http://{host}"
        return f"http://{host}:{self._port}"

    @property
    def wifi_configured(self) -> bool:
        return bool(self._wifi_ssid)

    def debug_context(self) -> dict[str, object]:
        """Return a safe debug snapshot for logging."""
        return {
            "entry_id": self._entry_id,
            "host": self._host,
            "port": self._port,
            "wake_path": self._wake_path,
            "ble_address": self._ble_address,
            "wifi_ssid": self._wifi_ssid,
            "wifi_interface": self._wifi_interface,
            "wifi_backend": self._wifi_backend,
            "wifi_use_sudo": self._wifi_use_sudo,
            "wifi_preconnect_ble": self._wifi_preconnect_ble,
            "timeout": self._timeout,
        }

    def _sudo_prefix(self, command: list[str]) -> list[str]:
        """Prefix command with sudo if configured."""
        if self._wifi_use_sudo:
            return ["sudo"] + command
        return command

    async def async_wake(self) -> None:
        """Trigger a wake request for the camera."""
        _LOGGER.debug("Wake requested: %s", self.debug_context())
        wake_error: WildlifeCamError | None = None
        if self._ble_address:
            try:
                await self._async_wake_ble()
            except WildlifeCamError as err:
                wake_error = err
                if self._wifi_ssid:
                    _LOGGER.warning(
                        "BLE wake failed; continuing with WiFi connect: %s", err
                    )
                else:
                    raise
        else:
            try:
                await self._async_wake_http()
            except WildlifeCamError as err:
                wake_error = err
                if self._wifi_ssid:
                    _LOGGER.warning(
                        "HTTP wake failed; continuing with WiFi connect: %s", err
                    )
                else:
                    raise
        if not self._wifi_ssid:
            if wake_error is not None:
                raise wake_error
            _LOGGER.debug("WiFi SSID not configured; skipping WiFi connect/download")
            return
        await self._async_wait_for_wifi_and_connect()
        try:
            await self._async_sync_media()
        finally:
            await self._async_disconnect_wifi()

    async def async_connect_wifi(self) -> None:
        """Connect the host WiFi interface to the camera."""
        _LOGGER.debug("Connect WiFi requested: %s", self.debug_context())
        await self._async_connect_wifi_backend(
            timeout=max(self._timeout, 20),
            preconnect_ble=True,
        )

    async def _async_connect_wifi_backend(
        self,
        *,
        timeout: int,
        preconnect_ble: bool,
        backend: str | None = None,
    ) -> None:
        if not self._wifi_ssid:
            raise WildlifeCamError("WiFi SSID is not configured")
        if preconnect_ble and self._wifi_preconnect_ble:
            try:
                await self._async_wifi_preconnect_ble()
            except WildlifeCamError as err:
                _LOGGER.warning("WiFi preconnect BLE failed; continuing: %s", err)
        connect_timeout = max(timeout, 5)
        backend = backend or self._select_wifi_backend()
        await self._async_validate_wifi_backend(backend)
        _LOGGER.debug(
            "Connecting to WiFi SSID %s using %s (interface=%s, timeout=%s)",
            self._wifi_ssid,
            backend,
            self._wifi_interface,
            connect_timeout,
        )
        if backend == "nmcli":
            command = self._build_wifi_connect_command(connect_timeout)
            await self._async_run_command(command, timeout=connect_timeout + 5)
            return
        if backend == "iwctl":
            await self._async_connect_wifi_iwctl(connect_timeout)
            return
        if backend == "wpa_cli":
            await self._async_connect_wifi_wpa_cli(connect_timeout + 5)
            return
        raise WildlifeCamError(f"Unsupported WiFi backend: {backend}")

    async def _async_wait_for_wifi_and_connect(self) -> None:
        if not self._wifi_ssid:
            return

        total_timeout = 120
        loop = asyncio.get_running_loop()
        deadline = loop.time() + total_timeout

        if self._wifi_preconnect_ble:
            try:
                await self._async_wifi_preconnect_ble()
            except WildlifeCamError as err:
                _LOGGER.warning("WiFi preconnect BLE failed; continuing: %s", err)

        backend = self._select_wifi_backend()
        await self._async_validate_wifi_backend(backend)
        _LOGGER.debug(
            "Waiting for WiFi SSID %s using %s (timeout=%ss)",
            self._wifi_ssid,
            backend,
            total_timeout,
        )
        attempt = 0
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise WildlifeCamError("WiFi connect timed out")
            attempt += 1
            scan_timeout = max(5, min(10, int(remaining)))
            found = False
            try:
                found = await self._async_wifi_ssid_available(backend, scan_timeout)
            except WildlifeCamError as err:
                _LOGGER.debug("WiFi scan failed: %s", err)
            if found:
                _LOGGER.debug("WiFi SSID %s found, connecting", self._wifi_ssid)
            else:
                _LOGGER.debug(
                    "WiFi SSID %s not found yet (attempt %s)", self._wifi_ssid, attempt
                )
            connect_timeout = max(5, min(20, int(remaining)))
            try:
                await self._async_connect_wifi_backend(
                    timeout=connect_timeout,
                    preconnect_ble=False,
                    backend=backend,
                )
                return
            except WildlifeCamError as err:
                _LOGGER.debug("WiFi connect attempt failed: %s", err)
            await asyncio.sleep(min(5, max(0.0, deadline - loop.time())))

    async def _async_sync_media(self) -> None:
        if self._hass is None:
            raise WildlifeCamError("Home Assistant is not available for downloads")
        if not self._wifi_ssid:
            raise WildlifeCamError("WiFi SSID is not configured")
        async with self._download_lock:
            _LOGGER.debug("Starting media sync")
            photos = await self.async_list_photos()
            videos = await self.async_list_videos()
            new_photos = await self._async_download_new_files(photos, "photos")
            new_videos = await self._async_download_new_files(videos, "videos")
            _LOGGER.debug(
                "Media sync complete (new photos=%s, new videos=%s)",
                new_photos,
                new_videos,
            )

    async def _async_download_new_files(
        self, files: list[MediaFile], category: str
    ) -> int:
        if self._hass is None:
            raise WildlifeCamError("Home Assistant is not available for downloads")
        root_dir, state_path = self._download_paths()
        category_dir = root_dir / category
        await asyncio.to_thread(category_dir.mkdir, parents=True, exist_ok=True)

        # Clean up any stale .part files from previous failed downloads
        await self._async_cleanup_part_files(category_dir)

        downloaded = await self._async_load_downloaded(state_path)
        downloaded_count = 0
        for media_file in sorted(files, key=lambda entry: entry.time_code):
            key = media_file.href
            filename = _safe_filename(media_file.name)
            target = category_dir / filename
            exists = await asyncio.to_thread(target.exists)
            if key in downloaded and exists:
                continue
            if exists and key not in downloaded:
                downloaded.add(key)
                continue
            await self._async_download_file(media_file, target)
            downloaded.add(key)
            downloaded_count += 1
            await self._async_save_downloaded(state_path, downloaded)
        return downloaded_count

    async def _async_download_file(self, media_file: MediaFile, target: Path) -> None:
        url = self._build_url(media_file.href)
        temp_path = target.with_suffix(target.suffix + ".part")
        timeout = max(self._timeout, 60)
        _LOGGER.debug("Downloading %s -> %s", url, target)
        try:
            async with async_timeout(timeout):
                async with self._session.get(url) as resp:
                    resp.raise_for_status()
                    content = await resp.read()
            await asyncio.to_thread(_write_file_sync, temp_path, content)
            await asyncio.to_thread(temp_path.replace, target)
        except (aiohttp.ClientError, TimeoutError, asyncio.TimeoutError) as err:
            # Clean up partial file on failure
            if await asyncio.to_thread(temp_path.exists):
                await asyncio.to_thread(temp_path.unlink)
            raise WildlifeCamError(f"Download failed for {media_file.name}: {err}") from err

    async def _async_cleanup_part_files(self, directory: Path) -> None:
        """Remove stale .part files from previous failed downloads."""
        def _cleanup() -> int:
            count = 0
            if not directory.exists():
                return count
            for part_file in directory.glob("*.part"):
                try:
                    part_file.unlink()
                    count += 1
                except OSError as err:
                    _LOGGER.debug("Failed to remove stale .part file %s: %s", part_file, err)
            return count

        removed = await asyncio.to_thread(_cleanup)
        if removed:
            _LOGGER.debug("Cleaned up %s stale .part files from %s", removed, directory)

    async def _async_load_downloaded(self, state_path: Path) -> set[str]:
        if not await asyncio.to_thread(state_path.exists):
            return set()

        def _read() -> set[str]:
            with state_path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
            return set(data.get("downloaded", []))

        try:
            return await asyncio.to_thread(_read)
        except Exception as err:
            _LOGGER.debug("Failed to read download state: %s", err)
            return set()

    async def _async_save_downloaded(self, state_path: Path, downloaded: set[str]) -> None:
        state_path.parent.mkdir(parents=True, exist_ok=True)

        def _write() -> None:
            payload = {"downloaded": sorted(downloaded)}
            with state_path.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle)

        await asyncio.to_thread(_write)

    def _download_paths(self) -> tuple[Path, Path]:
        if self._hass is None:
            raise WildlifeCamError("Home Assistant is not available for downloads")
        entry_key = self._entry_id or f"{self._host}_{self._port}".replace(":", "_")
        root_dir = Path(self._hass.config.path("media", "wildlife_cam", entry_key))
        state_path = root_dir / "downloaded.json"
        return root_dir, state_path

    async def _async_wait_for_wifi_ssid(self, deadline: float, backend: str) -> None:
        if not self._wifi_ssid:
            raise WildlifeCamError("WiFi SSID is not configured")

        loop = asyncio.get_running_loop()
        interval = 5
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise WildlifeCamError("Camera WiFi SSID not found")
            timeout = max(5, min(10, int(remaining)))
            try:
                if await self._async_wifi_ssid_available(backend, timeout):
                    return
            except WildlifeCamError as err:
                _LOGGER.debug("WiFi scan failed: %s", err)
            await asyncio.sleep(min(interval, remaining))

    async def _async_validate_wifi_backend(self, backend: str) -> None:
        if backend == "nmcli":
            if not self._wifi_interface:
                interface = None
                try:
                    interface = await self._async_detect_nmcli_interface()
                except WildlifeCamError as err:
                    _LOGGER.debug("nmcli interface detection failed: %s", err)
                if not interface:
                    interface = await self._async_detect_wireless_interface()
                # Only set if still unset (avoid race condition)
                if interface and not self._wifi_interface:
                    _LOGGER.debug("Auto-detected WiFi interface for nmcli: %s", interface)
                    self._wifi_interface = interface
            return
        if backend == "iwctl":
            interface = self._wifi_interface
            if not interface:
                try:
                    interface = await self._async_detect_iwctl_interface()
                except WildlifeCamError as err:
                    _LOGGER.debug("iwctl interface detection failed: %s", err)
            if not interface:
                interface = await self._async_detect_wireless_interface()
            if not interface:
                raise WildlifeCamError("WiFi interface is required for iwctl")
            # Only set if still unset (avoid race condition)
            if not self._wifi_interface:
                self._wifi_interface = interface
            return
        if backend == "wpa_cli":
            if not self._wifi_interface:
                interface = await self._async_detect_wireless_interface()
                # Only set if still unset (avoid race condition)
                if interface and not self._wifi_interface:
                    _LOGGER.debug(
                        "Auto-detected WiFi interface for wpa_cli: %s", interface
                    )
                    self._wifi_interface = interface
            if not self._wifi_interface:
                raise WildlifeCamError("WiFi interface is required for wpa_cli")

    async def _async_wifi_ssid_available(self, backend: str, timeout: int) -> bool:
        if backend == "nmcli":
            return await self._async_wifi_ssid_available_nmcli(timeout)
        if backend == "iwctl":
            return await self._async_wifi_ssid_available_iwctl(timeout)
        if backend == "wpa_cli":
            return await self._async_wifi_ssid_available_wpa_cli(timeout)
        raise WildlifeCamError(f"Unsupported WiFi backend: {backend}")

    async def _async_wifi_ssid_available_nmcli(self, timeout: int) -> bool:
        if shutil.which("nmcli") is None:
            raise WildlifeCamError("nmcli is not available to scan WiFi")
        rescan_cmd = self._sudo_prefix(["nmcli", "dev", "wifi", "rescan"])
        if self._wifi_interface:
            rescan_cmd += ["ifname", self._wifi_interface]
        await self._async_run_command_capture(rescan_cmd, timeout=timeout)

        list_cmd = self._sudo_prefix(["nmcli", "-t", "-f", "SSID", "dev", "wifi", "list"])
        if self._wifi_interface:
            list_cmd += ["ifname", self._wifi_interface]
        stdout, _, returncode = await self._async_run_command_capture(
            list_cmd, timeout=timeout
        )
        if returncode != 0:
            return False
        ssid = self._wifi_ssid or ""
        return any(line.strip() == ssid for line in stdout.splitlines())

    async def _async_wifi_ssid_available_iwctl(self, timeout: int) -> bool:
        if shutil.which("iwctl") is None:
            raise WildlifeCamError("iwctl is not available to scan WiFi")
        interface = self._wifi_interface or await self._async_detect_iwctl_interface()
        if not interface:
            raise WildlifeCamError("WiFi interface is required for iwctl")
        await self._async_run_command_capture(
            self._sudo_prefix(["iwctl", "station", interface, "scan"]), timeout=timeout
        )
        stdout, _, returncode = await self._async_run_command_capture(
            self._sudo_prefix(["iwctl", "station", interface, "get-networks"]), timeout=timeout
        )
        if returncode != 0:
            return False
        ssid = self._wifi_ssid or ""
        for line in stdout.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("Network"):
                continue
            parts = stripped.split()
            if not parts:
                continue
            name = parts[0].lstrip("*>")
            if name == ssid:
                return True
        return False

    async def _async_wifi_ssid_available_wpa_cli(self, timeout: int) -> bool:
        if shutil.which("wpa_cli") is None:
            raise WildlifeCamError("wpa_cli is not available to scan WiFi")
        if not self._wifi_interface:
            raise WildlifeCamError("WiFi interface is required for wpa_cli")
        iface = self._wifi_interface
        await self._async_run_command_capture(
            self._sudo_prefix(["wpa_cli", "-i", iface, "scan"]), timeout=timeout
        )
        stdout, _, returncode = await self._async_run_command_capture(
            self._sudo_prefix(["wpa_cli", "-i", iface, "scan_results"]), timeout=timeout
        )
        if returncode != 0:
            return False
        ssid = self._wifi_ssid or ""
        for line in stdout.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("bssid"):
                continue
            parts = stripped.split("\t")
            if len(parts) < 5:
                continue
            if parts[-1] == ssid:
                return True
        return False

    async def _async_disconnect_wifi(self) -> None:
        if not self._wifi_ssid:
            return
        backend = self._select_wifi_backend()
        if backend == "nmcli":
            await self._async_disconnect_wifi_nmcli()
            return
        if backend == "iwctl":
            await self._async_disconnect_wifi_iwctl()
            return
        if backend == "wpa_cli":
            await self._async_disconnect_wifi_wpa_cli()
            return
        raise WildlifeCamError(f"Unsupported WiFi backend: {backend}")

    async def _async_disconnect_wifi_nmcli(self) -> None:
        if shutil.which("nmcli") is None:
            raise WildlifeCamError("nmcli is not available to disconnect WiFi")
        iface = self._wifi_interface or await self._async_detect_nmcli_interface()
        if not iface:
            raise WildlifeCamError("WiFi interface is required to disconnect WiFi")
        await self._async_run_command_capture(
            self._sudo_prefix(["nmcli", "dev", "disconnect", iface]), timeout=10
        )

    async def _async_detect_nmcli_interface(self) -> str | None:
        stdout, _, returncode = await self._async_run_command_capture(
            self._sudo_prefix(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev"]),
            timeout=10,
        )
        if returncode != 0:
            return None
        preferred = None
        for line in stdout.splitlines():
            parts = line.split(":", 3)
            if len(parts) < 4:
                continue
            device, dev_type, state, connection = parts
            if dev_type != "wifi":
                continue
            if state == "connected" and connection == (self._wifi_ssid or ""):
                return device
            if state == "connected":
                preferred = device
        return preferred

    async def _async_disconnect_wifi_iwctl(self) -> None:
        if shutil.which("iwctl") is None:
            raise WildlifeCamError("iwctl is not available to disconnect WiFi")
        interface = self._wifi_interface or await self._async_detect_iwctl_interface()
        if not interface:
            raise WildlifeCamError("WiFi interface is required for iwctl")
        await self._async_run_command_capture(
            self._sudo_prefix(["iwctl", "station", interface, "disconnect"]), timeout=10
        )

    async def _async_disconnect_wifi_wpa_cli(self) -> None:
        if shutil.which("wpa_cli") is None:
            raise WildlifeCamError("wpa_cli is not available to disconnect WiFi")
        if not self._wifi_interface:
            raise WildlifeCamError("WiFi interface is required for wpa_cli")
        await self._async_run_command_capture(
            self._sudo_prefix(["wpa_cli", "-i", self._wifi_interface, "disconnect"]), timeout=10
        )

    async def async_list_photos(self) -> list[MediaFile]:
        return await self._async_list_dir("PHOTO", media_type="image")

    async def async_list_videos(self) -> list[MediaFile]:
        return await self._async_list_dir("MOVIE", media_type="video")

    def build_media_url(self, href: str) -> str:
        """Build a full URL for the given href."""
        return self._build_url(href)

    def build_thumbnail_url(self, href: str) -> str:
        """Build a thumbnail URL for the given href."""
        return f"{self.build_media_url(href)}?custom=1&cmd=4001"

    async def _async_list_dir(self, name: str, media_type: str) -> list[MediaFile]:
        base_dir = f"/DCIM/{name}/"
        url = self._build_url(base_dir)
        html = await self._async_fetch_text(url, log_on_error=False)
        if not html:
            return []
        entries = list(self._parse_listing(html, media_type=media_type))
        if entries:
            return entries
        return list(
            self._parse_legacy_listing(html, base_dir=base_dir, media_type=media_type)
        )

    async def _async_wake_http(self) -> None:
        if not self._wake_path:
            raise WildlifeCamError("Wake path is not configured")
        await self._async_fetch_text(self._wake_path, log_on_error=True)

    async def _async_wake_ble(self) -> None:
        await self._async_ble_command(self._ble_command)

    async def _async_wifi_preconnect_ble(self) -> None:
        if not self._ble_address:
            raise WildlifeCamError("BLE address is not configured for WiFi preconnect")
        await self._async_ble_command(self._wifi_preconnect_command)

    async def _async_ble_command(self, command: str) -> None:
        if self._hass is None:
            raise WildlifeCamError("Home Assistant is not available for BLE commands")
        if not self._ble_char_uuid:
            raise WildlifeCamError("BLE characteristic UUID is not configured")
        if not self._ble_address:
            raise WildlifeCamError("BLE address is not configured")
        if (
            bluetooth.async_scanner_count(self._hass, connectable=True) == 0
            and bluetooth.async_scanner_count(self._hass, connectable=False) == 0
        ):
            raise WildlifeCamError("No Bluetooth scanner available")

        device = await self._async_find_ble_device()
        if device is None:
            raise WildlifeCamError("Bluetooth device not found")

        try:
            data = _encode_command(command)
            ble_callback = lambda: bluetooth.async_ble_device_from_address(
                self._hass, self._ble_address, connectable=True
            ) or bluetooth.async_ble_device_from_address(
                self._hass, self._ble_address, connectable=False
            )
            client = await establish_connection(
                _BLEAK_CLIENT_CLASS,
                device,
                self._ble_address,
                ble_device_callback=ble_callback,
            )
            try:
                if not client.is_connected:
                    raise WildlifeCamError("Bluetooth connection failed")
                await client.write_gatt_char(self._ble_char_uuid, data, response=False)
            finally:
                await client.disconnect()
        except BleakOutOfConnectionSlotsError as err:
            raise WildlifeCamError(
                "Bluetooth adapter has no free connection slots. "
                "Disconnect other BLE devices or add a proxy closer to the camera."
            ) from err
        except Exception as err:
            raise WildlifeCamError(f"Bluetooth command failed: {err}") from err

    async def _async_find_ble_device(self) -> bluetooth.BLEDevice | None:
        device = bluetooth.async_ble_device_from_address(
            self._hass, self._ble_address, connectable=True
        )
        if device is not None:
            return device
        device = bluetooth.async_ble_device_from_address(
            self._hass, self._ble_address, connectable=False
        )
        if device is not None:
            return device
        device = await self._async_wait_for_advertisement(
            address=self._ble_address, connectable=True
        )
        if device is not None:
            return device
        device = await self._async_wait_for_advertisement(
            address=self._ble_address, connectable=False
        )
        if device is not None:
            return device
        if self._ble_service_uuid:
            device = await self._async_wait_for_advertisement(
                service_uuid=self._ble_service_uuid, connectable=True
            )
            if device is None:
                device = await self._async_wait_for_advertisement(
                    service_uuid=self._ble_service_uuid, connectable=False
                )
            if device is not None:
                discovered = _normalize_ble_address(getattr(device, "address", ""))
                if discovered and discovered != self._ble_address:
                    _LOGGER.debug(
                        "Updating BLE address to %s based on service UUID",
                        discovered,
                    )
                    self._ble_address = discovered
                return device
        return None

    async def _async_wait_for_advertisement(
        self,
        *,
        address: str | None = None,
        service_uuid: str | None = None,
        connectable: bool | None = None,
    ) -> bluetooth.BLEDevice | None:
        normalized_address = _normalize_ble_address(address) if address else None

        def _matches(info) -> bool:
            if normalized_address and info.address != normalized_address:
                return False
            if service_uuid:
                advertised = {uuid.lower() for uuid in (info.service_uuids or [])}
                if service_uuid.lower() not in advertised:
                    return False
            return True

        match_dict: dict[str, object] = {}
        if normalized_address:
            match_dict["address"] = normalized_address
        if connectable is not None:
            match_dict["connectable"] = connectable
        try:
            service_info = await bluetooth.async_process_advertisements(
                self._hass,
                _matches,
                match_dict or None,
                bluetooth.BluetoothScanningMode.ACTIVE,
                timeout=max(self._timeout, 20),
            )
        except asyncio.TimeoutError:
            return None
        except Exception as err:
            _LOGGER.debug("BLE discovery failed: %s", err)
            return None
        return service_info.device

    def _build_wifi_connect_command(self, wait_seconds: int) -> list[str]:
        if shutil.which("nmcli") is None:
            raise WildlifeCamError("nmcli is not available to connect WiFi")
        command = [
            "nmcli",
            "-w",
            str(wait_seconds),
            "dev",
            "wifi",
            "connect",
            self._wifi_ssid or "",
        ]
        if self._wifi_password:
            command += ["password", self._wifi_password]
        if self._wifi_interface:
            command += ["ifname", self._wifi_interface]
        return self._sudo_prefix(command)

    async def _async_connect_wifi_iwctl(self, wait_seconds: int) -> None:
        if shutil.which("iwctl") is None:
            raise WildlifeCamError("iwctl is not available to connect WiFi")
        interface = self._wifi_interface or await self._async_detect_iwctl_interface()
        if not interface:
            raise WildlifeCamError("WiFi interface is required for iwctl")
        command = ["iwctl"]
        if self._wifi_password:
            command += ["--passphrase", self._wifi_password]
        command += ["station", interface, "connect", self._wifi_ssid or ""]
        await self._async_run_command(self._sudo_prefix(command), timeout=wait_seconds + 5)

    async def _async_connect_wifi_wpa_cli(self, timeout: int) -> None:
        if shutil.which("wpa_cli") is None:
            raise WildlifeCamError("wpa_cli is not available to connect WiFi")
        if not self._wifi_interface:
            raise WildlifeCamError("WiFi interface is required for wpa_cli")
        iface = self._wifi_interface

        network_id = await self._async_wpa_cli_add_network(iface, timeout)
        await self._async_wpa_cli_command(
            ["set_network", network_id, "ssid", _quote_wpa_value(self._wifi_ssid or "")],
            timeout,
            iface=iface,
        )
        if self._wifi_password:
            await self._async_wpa_cli_command(
                [
                    "set_network",
                    network_id,
                    "psk",
                    _quote_wpa_value(self._wifi_password),
                ],
                timeout,
                iface=iface,
            )
        else:
            await self._async_wpa_cli_command(
                ["set_network", network_id, "key_mgmt", "NONE"],
                timeout,
                iface=iface,
            )
        await self._async_wpa_cli_command(
            ["enable_network", network_id], timeout, iface=iface
        )
        await self._async_wpa_cli_command(
            ["select_network", network_id], timeout, iface=iface
        )
        await self._async_wpa_cli_command(["reconnect"], timeout, iface=iface)

    async def _async_wpa_cli_add_network(self, iface: str, timeout: int) -> str:
        output = await self._async_wpa_cli_command(["add_network"], timeout, iface=iface)
        network_id = output.strip()
        if not network_id.isdigit():
            raise WildlifeCamError(f"wpa_cli add_network failed: {output}")
        return network_id

    async def _async_wpa_cli_command(
        self, args: list[str], timeout: int, iface: str | None = None
    ) -> str:
        command = ["wpa_cli"]
        if iface:
            command += ["-i", iface]
        command += args
        stdout, stderr, returncode = await self._async_run_command_capture(
            self._sudo_prefix(command), timeout=timeout
        )
        if returncode != 0:
            message = (stderr or stdout).strip() or f"exit code {returncode}"
            raise WildlifeCamError(f"wpa_cli failed: {message}")
        output = stdout.strip()
        if output.startswith("FAIL"):
            raise WildlifeCamError(f"wpa_cli failed: {output}")
        return output

    async def _async_detect_iwctl_interface(self) -> str | None:
        stdout, _, returncode = await self._async_run_command_capture(
            self._sudo_prefix(["iwctl", "device", "list"]), timeout=10
        )
        if returncode != 0:
            return None
        for line in stdout.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("Name") or stripped.startswith("-"):
                continue
            parts = stripped.split()
            if not parts:
                continue
            if "station" in parts:
                return parts[0]
        return None

    async def _async_detect_wireless_interface(self) -> str | None:
        def _detect() -> str | None:
            base = Path("/sys/class/net")
            if not base.exists():
                return None
            candidates: list[str] = []
            for entry in base.iterdir():
                if not entry.is_dir():
                    continue
                if entry.name == "lo":
                    continue
                if (entry / "wireless").exists():
                    candidates.append(entry.name)
            if not candidates:
                return None
            candidates.sort(key=lambda name: (0 if name.startswith("wl") else 1, name))
            return candidates[0]

        return await asyncio.to_thread(_detect)

    def _select_wifi_backend(self) -> str:
        backend = self._wifi_backend or DEFAULT_WIFI_BACKEND
        if backend not in WIFI_BACKENDS:
            raise WildlifeCamError(f"Unsupported WiFi backend: {backend}")
        if backend == "auto":
            for candidate in ("nmcli", "iwctl", "wpa_cli"):
                if shutil.which(candidate) is not None:
                    return candidate
            raise WildlifeCamError("No supported WiFi backend found (nmcli/iwctl/wpa_cli)")
        if shutil.which(backend) is None:
            raise WildlifeCamError(f"{backend} is not available to connect WiFi")
        return backend

    async def _async_run_command(self, command: list[str], timeout: int) -> None:
        stdout, stderr, returncode = await self._async_run_command_capture(
            command, timeout
        )
        if returncode != 0:
            message = (stderr or stdout).strip() or f"exit code {returncode}"
            raise WildlifeCamError(f"WiFi connect failed: {message}")

    async def _async_run_command_capture(
        self, command: list[str], timeout: int
    ) -> tuple[str, str, int]:
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as err:
            raise WildlifeCamError(f"Command not found: {command[0]}") from err

        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
        except asyncio.TimeoutError as err:
            process.kill()
            await process.communicate()
            raise WildlifeCamError("WiFi connect timed out") from err

        stdout_text = stdout.decode(errors="replace").strip()
        stderr_text = stderr.decode(errors="replace").strip()
        return stdout_text, stderr_text, process.returncode

    async def _async_fetch_text(self, url: str, log_on_error: bool) -> str | None:
        url = self._build_url(url)
        try:
            async with async_timeout(self._timeout):
                resp = await self._session.get(url)
                resp.raise_for_status()
                return await resp.text()
        except (aiohttp.ClientError, TimeoutError, asyncio.TimeoutError) as err:
            if log_on_error:
                _LOGGER.warning("Camera request failed for %s: %s", url, err)
            return None

    def _build_url(self, value: str) -> str:
        value = _normalize_ambarella_path(value)
        if value.startswith("http://") or value.startswith("https://"):
            return value
        if not value.startswith("/"):
            value = f"/{value}"
        return f"{self.base_url}{value}"

    def _resolve_host(self) -> str:
        if self._host.lower() == "auto":
            return DEFAULT_AUTO_HOST
        return self._host

    def _parse_listing(self, html: str, media_type: str) -> Iterable[MediaFile]:
        start = html.find("<tr><td><a href=")
        if start == -1:
            return []
        html = html[start:]
        end = html.find("<tr><td colspan=")
        if end != -1:
            html = html[:end]

        rows = html.split('">Remove</a>')
        entries: list[MediaFile] = []
        for row in rows:
            cleaned = (
                row.replace('<tr><td><a href="', "")
                .replace('\"><b>', ",")
                .replace("</b></a><td align=right> ", ",")
                .replace("\n<td align=right><a href=\"", ",")
                .replace("<td align=right>", ",")
                .strip()
            )
            if not cleaned:
                continue
            parts = [part.strip() for part in cleaned.split(",") if part.strip()]
            if len(parts) < 4:
                continue
            href = _normalize_ambarella_path(parts[0])
            name = parts[1]
            size = parts[2]
            time = parts[3]

            name_lower = name.lower()
            if media_type == "image" and not name_lower.endswith(".jpg"):
                continue
            if media_type == "video" and not name_lower.endswith(".mp4"):
                continue

            time_code = _time_code(time)

            entries.append(
                MediaFile(
                    name=name,
                    href=href,
                    size=size,
                    time=time,
                    time_code=time_code,
                    media_type=media_type,
                )
            )

        return sorted(entries, key=lambda entry: entry.time_code, reverse=True)

    def _parse_legacy_listing(
        self, html: str, base_dir: str, media_type: str
    ) -> Iterable[MediaFile]:
        entries: list[MediaFile] = []
        cursor = html
        while True:
            start = cursor.find("<tr><td>")
            if start <= 0 or start + 8 >= len(cursor):
                break
            cursor = cursor[start:]
            name_start = cursor.find("<b>")
            name_end = cursor.find("</b>")
            if name_start <= 0 or name_start + 3 >= name_end:
                break
            name = cursor[name_start + 3 : name_end].strip()
            cursor = cursor[name_end:]

            time_start = cursor.find("<td align=right>")
            if time_start <= 0:
                break
            cursor = cursor[time_start + 16 :]
            time_end = cursor.find("\n<tr><td")
            if time_end <= 0:
                break
            time = cursor[:time_end].strip()
            cursor = cursor[time_end:]

            name_lower = name.lower()
            if media_type == "image" and not name_lower.endswith(".jpg"):
                continue
            if media_type == "video" and not name_lower.endswith(".mp4"):
                continue

            href = _normalize_ambarella_path(f"{base_dir.rstrip('/')}/{name}")
            time_code = _time_code(time)
            entries.append(
                MediaFile(
                    name=name,
                    href=href,
                    size="",
                    time=time,
                    time_code=time_code,
                    media_type=media_type,
                )
            )
        return sorted(entries, key=lambda entry: entry.time_code, reverse=True)


def _time_code(value: str) -> str:
    cleaned = value.replace("/", "").replace(":", "").replace(" ", "")
    return cleaned[2:] if len(cleaned) > 2 else cleaned


def _normalize_ble_address(address: str | None) -> str | None:
    if not address:
        return None
    cleaned = address.strip().replace("-", ":").upper()
    return cleaned or None


def _normalize_ambarella_path(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        return cleaned
    if cleaned.startswith(("http://", "https://")):
        return cleaned
    if cleaned.lower().startswith("a:"):
        cleaned = cleaned[2:]
    cleaned = cleaned.replace("\\", "/")
    if not cleaned.startswith("/"):
        cleaned = f"/{cleaned}"
    return cleaned


def _safe_filename(name: str) -> str:
    cleaned = name.strip().replace("/", "_").replace("\\", "_")
    return cleaned or "unknown"


def _write_file_sync(target: Path, content: bytes) -> None:
    with target.open("wb") as handle:
        handle.write(content)


def _encode_command(command: str) -> bytes:
    value = command.strip()
    if value.lower().startswith("hex:"):
        value = value[4:].strip()
        return bytes.fromhex(value.replace(" ", ""))
    if value.lower().startswith("0x"):
        return bytes.fromhex(value[2:])
    return value.encode()


def _quote_wpa_value(value: str) -> str:
    return f"\"{value}\""


class WildlifeCamError(Exception):
    """Error raised for Wildlife Cam failures."""
