# AirPlay Sensor for Home Assistant

[![CI](https://github.com/qlp/ha-airplay-sensor/actions/workflows/ci.yml/badge.svg)](https://github.com/qlp/ha-airplay-sensor/actions/workflows/ci.yml)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)

Know when someone is streaming to an AirPlay speaker, so Home Assistant can
switch on the amplifier, dim the lights, or pause the robot vacuum.

AirPlay Sensor adds an **AirPlay playing** binary sensor for each AirPlay 2
receiver you choose. It listens to the receiver's own network announcements
(mDNS/Bonjour). There's nothing to install on the speaker, no extra daemon, no
MQTT broker, no credentials, and no YAML.

| State         | Meaning                                                                    |
| ------------- | -------------------------------------------------------------------------- |
| `on`          | The receiver advertises an active AirPlay session.                         |
| `off`         | The receiver advertises valid status flags with no active session.         |
| `unavailable` | No current advertisement, or flags that can't be read. Never a guess. |

> [!IMPORTANT]
> This is a *session* sensor, not an audio detector. It is `on` while a device
> holds an AirPlay session with the receiver. It can't tell whether sound is
> coming out, or at what volume. See [Session semantics](#session-semantics).

## Contents

- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Installation](#installation)
- [Setup](#setup)
- [Session semantics](#session-semantics)
- [Supported devices](#supported-devices)
- [Example automations](#example-automations)
- [Troubleshooting](#troubleshooting)
- [Upgrading](#upgrading)
- [Removal](#removal)
- [Credits and license](#credits-and-license)

## How it works

Every AirPlay receiver announces an `_airplay._tcp` service on the local
network. That announcement includes a hexadecimal `flags` field. When either
of two status bits is set, an AirPlay session is active:

| Bit                | Most reliable on (upstream findings) |
| ------------------ | ------------------------------------ |
| `0x800` (bit 11)   | HomePod, Belkin Soundform            |
| `0x20000` (bit 17) | Apple TV                             |

The receiver re-announces its flags when they change. The integration
attaches to Home Assistant's **shared** Zeroconf instance, so it opens no
sockets of its own. It updates the sensor the moment an announcement arrives.
Nothing is polled: the only timer is one that fires exactly when a cached
announcement is due to expire.

The detection rule comes from Steve Cosman's
[airplay-music-watcher](https://github.com/scosman/airplay-music-watcher).
See [Credits](#credits-and-license).

## Requirements

- Home Assistant **2026.10 or newer**. The latest three monthly releases are
  supported and tested. Home Assistant OS, Container, Supervised, and Core
  installations all work.
- The `zeroconf` integration. It's part of `default_config` and is loaded
  automatically.
- The receiver and Home Assistant on the **same LAN/VLAN**, with multicast DNS
  (UDP 5353 to 224.0.0.251 / ff02::fb) passing between them:
  - Separate VLANs need an mDNS reflector/repeater (for example Avahi's
    `enable-reflector`, UniFi "mDNS", or OPNsense/pfSense mDNS repeater).
  - Wi-Fi "client isolation", "multicast to unicast" or IGMP snooping without
    a querier can drop the announcements.
  - Home Assistant Container needs `network_mode: host`.

## Installation

### HACS (recommended)

1. In HACS, open **⋮ → Custom repositories**. Add
   `https://github.com/qlp/ha-airplay-sensor` with type **Integration**.
2. Search for **AirPlay Sensor** and download it.
3. Restart Home Assistant.

### Manual

1. Download the latest release, or clone this repository.
2. Copy `custom_components/airplay_sensor` into your Home Assistant
   configuration directory, so you have
   `<config>/custom_components/airplay_sensor/manifest.json`.
3. Restart Home Assistant.

## Setup

Each receiver gets its own config entry, device, and sensor.

**Discovered receivers.** Home Assistant discovers AirPlay receivers on its
own. Open **Settings → Devices & services**, then **Add** the "AirPlay Sensor"
discovery and confirm. Ignore any device you don't want a sensor for.

**Adding by hand.** Go to **Settings → Devices & services → Add integration →
AirPlay Sensor**. The form lists the receivers that are advertising right now.
Pick one, or type one of these:

| You enter                                          | Matched against                                                          |
| -------------------------------------------------- | ------------------------------------------------------------------------ |
| A name, e.g. `Kitchen`                             | The AirPlay name (case-insensitive), or the full service name            |
| A MAC, e.g. `AA:BB:CC:DD:EE:01` or `aabbccddee01`  | The receiver's advertised `deviceid`                                     |
| An IP address, IPv4 or IPv6                        | The addresses in the receiver's current mDNS records                     |

The receiver **must be powered on and advertising** while you add it. The
integration resolves what you enter to the receiver's advertised identity and
stores that identity, not the name or IP:

- **Device ID (preferred):** survives renames and DHCP address changes.
- **Full service name (fallback, for receivers that advertise no device ID):**
  survives DHCP changes. Renaming the receiver breaks the link, which
  [reconfigure](#reconfigure) fixes.

An IP address is only a lookup key, so it doesn't work on its own. The
receiver must still be advertising over mDNS.

Setup errors explain themselves:

| Error              | What to do                                                                                                          |
| ------------------ | ------------------------------------------------------------------------------------------------------------------- |
| Not found          | The receiver isn't advertising. Check power and network (see [Requirements](#requirements)), then retry.            |
| Ambiguous          | Several receivers match, e.g. multi-room shairport-sync on one IP. Pick from the list, or use the name or MAC.     |
| Unsupported        | The device advertises AirPlay but no readable `flags`. Playback can't be detected.                                  |
| Already configured | This receiver already has a sensor.                                                                                 |

### Reconfigure

Open the entry's **⋮ → Reconfigure** menu to point an existing sensor at a
receiver again, for example after renaming a receiver that has no device ID,
or after replacing the hardware. The entity, its entity ID, and its history
are kept, and no duplicate is created. If you never renamed the entry, its
title follows the receiver's name.

## Session semantics

- **Start:** the sensor turns `on` within moments of a sender connecting. The
  receiver announces right away.
- **Pause:** a paused session stays connected, so the sensor can stay `on`
  for **about eight minutes** after you pause, until the sender drops the
  session. This is how the detection method behaves (observed upstream), not
  a delay this integration adds.
- **Disconnect:** choosing another output, or stopping from the sender, turns
  the sensor `off` almost immediately.
- **Grouped playback:** with several receivers in a group, each sensor reports
  its own receiver independently. Use a
  [binary sensor group](https://www.home-assistant.io/integrations/group/)
  for "any speaker playing".
- **Receiver switched off cleanly:** it sends an mDNS "goodbye", and the
  sensor becomes `unavailable` at once.
- **Receiver loses power abruptly:** no goodbye is sent. The last
  announcement stays valid until its lifetime (TTL) runs out, and then the
  sensor becomes `unavailable`. Apple devices typically give status
  announcements a 75-minute (4500 s) lifetime, so a receiver that loses power mid-session can stay `on`
  for up to that long. Automations should not assume `on` means audible (see
  examples).
- **Home Assistant restart:** the sensor starts `unavailable` and **never
  restores** an old value. It reports again as soon as the receiver's current
  announcement is seen, usually within seconds.
- **Unreadable flags:** a malformed or missing `flags` value makes the sensor
  `unavailable`, never `off`. It recovers by itself.

## Supported devices

The integration needs AirPlay 2 receivers that publish a `flags` TXT field.
This table separates evidence from different sources:

| Device                       | Evidence                                                                  |
| ---------------------------- | ------------------------------------------------------------------------- |
| HomePod / HomePod mini       | Upstream-reported (airplay-music-watcher)                                 |
| Apple TV (AirPlay 2)         | Upstream-reported                                                         |
| Belkin Soundform Connect     | Upstream-reported                                                         |
| Vizio TV (AirPlay 2)         | Upstream-reported                                                         |
| AirPlay 1-only receivers     | Untested, upstream and here                                               |
| *Hardware validated for this project* | *None yet.* Please [report your device](https://github.com/qlp/ha-airplay-sensor/issues/new?template=device_report.yml). |

"Upstream-reported" means the airplay-music-watcher author observed it working
with the same detection rule. This project's automated tests cover protocol
and integration behaviour, not specific hardware. A device moves into the
validated row once someone has worked through the
[real-device checklist](docs/real-device-checklist.md) on it.

## Example automations

Entity IDs follow your Home Assistant language when the sensor is created:
`binary_sensor.living_room_airplay_playing` in English, and
`binary_sensor.woonkamer_airplay_speelt` in Dutch, for example. Check the
**Entities** tab of the device for the exact ID, and adjust the examples.

Always decide what `unavailable` should mean. The examples below treat it as
"unknown, leave things alone".

**Switch the amplifier on while AirPlay is in use, and off after a quiet
period.**

```yaml
automation:
  - alias: "Hi-fi: on when AirPlay starts"
    triggers:
      - trigger: state
        entity_id: binary_sensor.living_room_airplay_playing
        to: "on"
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.amplifier

  - alias: "Hi-fi: off after 10 minutes without AirPlay"
    triggers:
      # Only a confirmed "off" counts. "unavailable" does not.
      - trigger: state
        entity_id: binary_sensor.living_room_airplay_playing
        to: "off"
        for: "00:10:00"
    actions:
      - action: switch.turn_off
        target:
          entity_id: switch.amplifier
```

**Turn the amplifier off if the receiver vanishes for a long time** (for
example after it loses power):

```yaml
  - alias: "Hi-fi: off when the receiver has been gone for 30 minutes"
    triggers:
      - trigger: state
        entity_id: binary_sensor.living_room_airplay_playing
        to: "unavailable"
        for: "00:30:00"
    actions:
      - action: switch.turn_off
        target:
          entity_id: switch.amplifier
```

**Conditions that tolerate `unavailable`:**

```yaml
conditions:
  # True only for a confirmed active session.
  - condition: state
    entity_id: binary_sensor.kitchen_airplay_playing
    state: "on"
  # True when not confirmed playing, including unknown and unavailable.
  - condition: not
    conditions:
      - condition: state
        entity_id: binary_sensor.kitchen_airplay_playing
        state: "on"
```

## Troubleshooting

**Start with diagnostics.** On the device page choose **⋮ → Download
diagnostics**. The file is redacted (no names, MACs, or IPs) and shows:

- `detection.resolution`: one of `resolved`, `not_advertising`, or
  `flags_not_interpretable`.
- The raw and parsed `flags`, and which detection bits are set.
- Browser health: whether it's running, how many valid advertisements it
  sees, and counts of resolve failures and expirations.

| Symptom                                 | Likely cause and fix                                                                                         |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| Receiver not in the setup list          | mDNS isn't reaching Home Assistant. See [Requirements](#requirements). Confirm with `avahi-browse -rt _airplay._tcp` or the Discovery app on another device on the same network. |
| Sensor always `unavailable`             | `resolution: not_advertising` means the same mDNS issue. `flags_not_interpretable` means the device is unsupported; please open a device report. |
| Sensor stays `on` after pausing          | Expected for about 8 minutes. See [Session semantics](#session-semantics).                                   |
| Sensor `on` but the speaker is silent    | A sender still holds a session (muted, or volume at zero). The sensor tracks sessions, not sound.           |
| Sensor stuck after a power cut           | It becomes `unavailable` when the last announcement expires. See [Session semantics](#session-semantics).   |
| Renamed receiver no longer tracked       | It has no device ID. Use [Reconfigure](#reconfigure).                                                        |

**Debug logging** shows every announcement and every decision, in plain words:

```text
Kitchen: flags 0x4 (no session bits) -> flags 0x20804 (session bits 0x800 + 0x20000)
Kitchen sensor: on, flags 0x20804 (session bits 0x800 + 0x20000)
Kitchen: gone, removed (goodbye or record lapsed)
```

Turn it on from the integration page (**⋮ → Enable debug logging**), or add
this to `configuration.yaml`:

```yaml
logger:
  logs:
    custom_components.airplay_sensor: debug
```

## Upgrading

HACS offers new releases automatically. For a manual install, replace the
`custom_components/airplay_sensor` folder. Restart Home Assistant afterwards.
Entities, IDs, and history carry over. Breaking changes, if any, are called
out in the [changelog](CHANGELOG.md) and the release notes.

## Removal

1. In **Settings → Devices & services → AirPlay Sensor**, delete each entry.
   This stops monitoring and removes the devices and entities.
2. Remove the repository in HACS, or delete
   `<config>/custom_components/airplay_sensor` for a manual install.
3. Restart Home Assistant.

The integration stores nothing outside its config entries.

## Credits and license

- Detection rule and device observations: Steve Cosman's
  [airplay-music-watcher](https://github.com/scosman/airplay-music-watcher)
  (MIT). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- Status-flag reference: the
  [openairplay specification](https://openairplay.github.io/airplay-spec/status_flags.html).

AirPlay is a trademark of Apple Inc. This project isn't affiliated with or
endorsed by Apple.

Released under the [MIT License](LICENSE). Contributions are welcome: see
[CONTRIBUTING.md](CONTRIBUTING.md).
