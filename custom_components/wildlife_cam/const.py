"""Constants for the Wildlife Cam integration."""

from homeassistant.const import Platform

DOMAIN = "wildlife_cam"

DEFAULT_NAME = "Wildlife Cam"
DEFAULT_HOST = "auto"
DEFAULT_AUTO_HOST = "192.168.8.120"
DEFAULT_PORT = 80
DEFAULT_TIMEOUT = 10
DEFAULT_WAKE_PATH = "/?custom=1&cmd=1001"
DEFAULT_BLE_SERVICE_UUID = "0000ffe0-0000-1000-8000-00805f9b34fb"
DEFAULT_BLE_CHAR_UUID = "0000ffe9-0000-1000-8000-00805f9b34fb"
DEFAULT_BLE_COMMAND = "GPIO3"
DEFAULT_WIFI_BACKEND = "auto"
DEFAULT_WIFI_PASSWORD = "12345678"
DEFAULT_WIFI_USE_SUDO = False
DEFAULT_WIFI_PRECONNECT_BLE = False
DEFAULT_WIFI_PRECONNECT_COMMAND = "GPIO3"

CONF_WAKE_PATH = "wake_path"
CONF_TIMEOUT = "timeout"
CONF_BLE_ADDRESS = "ble_address"
CONF_BLE_SERVICE_UUID = "ble_service_uuid"
CONF_BLE_CHAR_UUID = "ble_char_uuid"
CONF_BLE_COMMAND = "ble_wake_command"
CONF_WIFI_SSID = "wifi_ssid"
CONF_WIFI_PASSWORD = "wifi_password"
CONF_WIFI_INTERFACE = "wifi_interface"
CONF_WIFI_BACKEND = "wifi_backend"
CONF_WIFI_USE_SUDO = "wifi_use_sudo"
CONF_WIFI_PRECONNECT_BLE = "wifi_preconnect_ble"
CONF_WIFI_PRECONNECT_COMMAND = "wifi_preconnect_ble_command"

WIFI_BACKENDS = ("auto", "nmcli", "iwctl", "wpa_cli")

PLATFORMS = [Platform.BUTTON]
