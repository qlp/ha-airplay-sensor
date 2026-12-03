# Real-device checklist

Automated tests cover the protocol and Home Assistant behaviour. This
checklist covers what only hardware can prove. Work through it once per
receiver model, then submit the results with the
[device report](https://github.com/qlp/ha-airplay-sensor/issues/new?template=device_report.yml).

**Before you start**

- [ ] Note the Home Assistant version, the integration version, and the
      receiver's model and firmware.
- [ ] Enable debug logging (`custom_components.airplay_sensor: debug`).
- [ ] Open the sensor's history graph, and download diagnostics after each
      step that asks for it.

Record the time of each action and of each state change.

| #  | Step                                                                    | Expected                                                              | Observed |
| -- | ----------------------------------------------------------------------- | --------------------------------------------------------------------- | -------- |
| 1  | **Idle:** receiver on, nothing connected                                | `off`                                                                 |          |
| 2  | **Add** the receiver through discovery or by name, MAC, and IP           | Entry created; sensor `off`                                           |          |
| 3  | **Connect:** choose the receiver as AirPlay output, without playing      | Note whether it turns `on` (session open)                             |          |
| 4  | **Play** audio from an iPhone or Mac                                     | `on` within a few seconds                                             |          |
| 5  | **Pause** and wait 10 minutes                                            | Stays `on`, then `off` after about 8 minutes (note the actual time)   |          |
| 6  | **Play** again, then **disconnect** (choose another output)              | `on`, then `off` within seconds                                       |          |
| 7  | **Grouped:** play to this and another receiver, then remove this one     | Each sensor follows its own receiver                                  |          |
| 8  | **Clean power-off** (or disable AirPlay on the receiver)                 | `unavailable` within seconds (mDNS goodbye)                           |          |
| 9  | **Power on** again                                                       | Back to `off` without user action                                     |          |
| 10 | **Power loss while playing** (pull the plug)                             | Stays `on` until the TTL expires, then `unavailable`; note how long   |          |
| 11 | **Restart Home Assistant** while playing                                 | `unavailable` at start, then `on`; never a restored stale value       |          |
| 12 | **Restart Home Assistant** while idle                                    | `unavailable` at start, then `off`                                    |          |
| 13 | **DHCP change:** give the receiver a new IP address                      | Same entity keeps working                                             |          |
| 14 | **Rename** the receiver                                                  | With a device ID: keeps working. Without one: reconfigure restores it |          |
| 15 | **Download diagnostics**                                                 | No names, MACs, or IPs in the file; `resolution: resolved`            |          |

**Interpretation notes**

- In steps 4 and 5, record which bits diagnostics reports in
  `detection_bits_set`. That tells us whether `0x800`, `0x20000`, or both
  track sessions on this model.
- If the sensor is `unavailable` with `flags_not_interpretable`, attach the
  diagnostics. The `raw_flags` value is what we need.
