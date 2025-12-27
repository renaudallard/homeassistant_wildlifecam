# Wildlife Cam for Home Assistant

[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.3%2B-41BDF5)](https://www.home-assistant.io/)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-orange)](https://hacs.xyz/)
[![License: BSD 2-Clause](https://img.shields.io/badge/License-BSD%202--Clause-blue)](LICENSE)

Repository: https://github.com/renaudallard/homeassistant_wildlifecam

Home Assistant integration for Ambarella-based wildlife cameras (tested with Wolfang WT03).
It wakes the camera over BLE, connects the host WiFi to the camera AP, downloads new photos
and videos, then disconnects.

## Features

- Single "Wake and download" button runs the full flow
- Auto host support (auto -> 192.168.8.120) and default WiFi password (12345678)
- BLE scan in config and options flows
- Ambarella HTTP media listing (/DCIM/PHOTO, /DCIM/MOVIE) with thumbnails
- Downloads new files only and keeps a local archive
- Live browsing via Media Browser when the camera is reachable

## Compatibility

- Tested: Wolfang WT03
- Likely: Ambarella-based wildlife cameras with BLE wake and HTTP listings at
  /DCIM/PHOTO and /DCIM/MOVIE
- Not supported: Home Assistant OS (no host WiFi control)

## Requirements

Hardware:
- Bluetooth adapter (for BLE wake)
- WiFi adapter that can switch networks (managed mode)

Software:
- Home Assistant 2025.3+
- One WiFi backend: nmcli (NetworkManager), iwctl (iwd), or wpa_cli (wpa_supplicant)

Check availability:
```bash
which nmcli iwctl wpa_cli
```

## Installation

### HACS (recommended)

1. HACS > Integrations > three-dot menu > Custom repositories
2. Add this repository URL with category "Integration":
   https://github.com/renaudallard/homeassistant_wildlifecam
3. Install "Wildlife Cam"
4. Restart Home Assistant
5. Add the integration: Settings > Devices & Services > Add Integration > Wildlife Cam

### Manual

1. Copy `custom_components/wildlife_cam` into your Home Assistant config:
   `config/custom_components/wildlife_cam`
2. Restart Home Assistant
3. Add the integration from the UI

## Configuration

Basic:

| Field | Default | Notes |
|------|---------|-------|
| Host | auto | auto resolves to 192.168.8.120 |
| Port | 80 | HTTP port |
| Name | Wildlife Cam | Display name |
| BLE Address | - | Camera BLE MAC |
| WiFi SSID | - | Camera AP SSID |
| WiFi Password | 12345678 | Default from APK |
| WiFi Interface | auto | e.g. wlan0 (auto-detect) |
| WiFi Backend | auto | nmcli, iwctl, or wpa_cli |
| Use sudo | false | Prefix WiFi commands with sudo |

Advanced:

| Field | Default | Notes |
|------|---------|-------|
| Wake Path | /?custom=1&cmd=1001 | HTTP wake endpoint |
| Timeout | 10 | HTTP timeout in seconds |
| BLE Service UUID | 0000ffe0-0000-1000-8000-00805f9b34fb | BLE service UUID |
| BLE Char UUID | 0000ffe9-0000-1000-8000-00805f9b34fb | BLE characteristic UUID |
| BLE Command | GPIO3 | BLE wake command |
| WiFi Pre-connect BLE | false | Send BLE command before WiFi connect |
| WiFi Pre-connect Command | GPIO3 | Command sent when enabled |

## Usage

### Entities

| Entity | Type | Description |
|--------|------|-------------|
| Wake and download | Button | Wake camera, connect WiFi, download new media, disconnect |

### Automation example

```yaml
automation:
  - alias: "Download wildlife media"
    trigger:
      - platform: time
        at: "06:00:00"
    action:
      - service: button.press
        target:
          entity_id: button.<your_wake_and_download_entity_id>
```

## Media

Downloaded files are stored in:

```
config/media/wildlife_cam/<entry_id>/photos
config/media/wildlife_cam/<entry_id>/videos
```

They appear under Media Browser > My media. The Wildlife Cam media source provides
live browsing when the camera is reachable.

## Permissions and host access

This integration runs `nmcli`, `iwctl`, or `wpa_cli` on the host. The Home Assistant
user needs permission to control WiFi. Choose one of the methods below based on your
backend.

### Method 1: Sudoers (Recommended - works with all backends)

Enable "Use sudo for WiFi commands" in the integration config, then create
`/etc/sudoers.d/homeassistant-wifi`:

```
homeassistant ALL=(ALL) NOPASSWD: /usr/bin/nmcli
homeassistant ALL=(ALL) NOPASSWD: /usr/bin/iwctl
homeassistant ALL=(ALL) NOPASSWD: /usr/bin/wpa_cli
```

Set permissions:
```bash
sudo chmod 440 /etc/sudoers.d/homeassistant-wifi
```

### Method 2: Group membership

```bash
# Add to network groups
sudo usermod -aG netdev homeassistant
sudo usermod -aG bluetooth homeassistant

# Restart Home Assistant
sudo systemctl restart home-assistant
```

### Method 3: Polkit rule (nmcli only)

Create `/etc/polkit-1/rules.d/50-homeassistant-network.rules`:

```javascript
polkit.addRule(function(action, subject) {
    if (action.id.indexOf("org.freedesktop.NetworkManager") == 0 &&
        subject.user == "homeassistant") {
        return polkit.Result.YES;
    }
});
```

Then reload:
```bash
sudo systemctl restart polkit
```

### Method 4: D-Bus policy (iwctl only)

Create `/etc/dbus-1/system.d/iwd-homeassistant.conf`:

```xml
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig>
  <policy user="homeassistant">
    <allow send_destination="net.connman.iwd"/>
  </policy>
</busconfig>
```

Then reload:
```bash
sudo systemctl reload dbus
```

### Method 5: wpa_supplicant socket access (wpa_cli only)

Edit `/etc/wpa_supplicant/wpa_supplicant.conf`:
```
ctrl_interface=DIR=/var/run/wpa_supplicant GROUP=netdev
```

Then:
```bash
sudo usermod -aG netdev homeassistant
sudo systemctl restart wpa_supplicant
```

### Verify permissions

```bash
# Switch to HA user and test
sudo -u homeassistant -s

# Test nmcli
nmcli dev wifi list

# Test iwctl
iwctl station wlan0 scan

# Test wpa_cli
wpa_cli -i wlan0 scan
```

### Home Assistant Container (Docker)

```yaml
services:
  homeassistant:
    image: ghcr.io/home-assistant/home-assistant:stable
    network_mode: host
    privileged: true
    volumes:
      - ./config:/config
      - /var/run/dbus:/var/run/dbus:ro
      - /run/wpa_supplicant:/run/wpa_supplicant
    devices:
      - /dev/bus/usb:/dev/bus/usb
```

Alternative without privileged mode:

```yaml
services:
  homeassistant:
    image: ghcr.io/home-assistant/home-assistant:stable
    network_mode: host
    cap_add:
      - NET_ADMIN
      - NET_RAW
    volumes:
      - ./config:/config
      - /var/run/dbus:/var/run/dbus:ro
      - /run/wpa_supplicant:/run/wpa_supplicant
    devices:
      - /dev/bus/usb:/dev/bus/usb
```

## Troubleshooting

Enable debug logging:

```yaml
logger:
  default: info
  logs:
    custom_components.wildlife_cam: debug
```

Common issues:

| Issue | Likely cause | Fix |
|------|--------------|-----|
| No Bluetooth scanner available | Bluetooth integration not set up | Enable Bluetooth integration in HA |
| Bluetooth device not found | Camera not advertising | Wake camera and rescan |
| WiFi connect timed out | Camera AP not broadcasting | Wake camera, verify SSID |
| WiFi interface required | Auto-detect failed | Set `WiFi Interface` explicitly |
| No supported WiFi backend | Missing tools | Install nmcli, iwctl, or wpa_cli |

## Network considerations

This integration temporarily switches the host WiFi to the camera AP. During sync:

- Home Assistant loses its main WiFi connection
- Other network-dependent integrations may fail temporarily

Recommendations:
- Use wired Ethernet for Home Assistant if possible
- Schedule syncs during low-activity periods

## License

BSD 2-Clause License. See `LICENSE`.

## Version

0.3.24
