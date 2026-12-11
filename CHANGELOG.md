# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-11

First release.

### Added

- "AirPlay playing" binary sensor per AirPlay 2 receiver, driven by mDNS
  status flags (`0x800` or `0x20000`, after airplay-music-watcher).
- UI setup from discovered receivers, or by name, MAC, or IP. Zeroconf
  discovery with confirmation. Reconfiguration that keeps the entity.
- Redacted diagnostics with detection and resolution status.
- Support for Home Assistant 2026.10, 2026.11, and 2026.12.
- Debug logging that explains every announcement and state decision.
- Dutch translation.

### Fixed

- Flag changes could apply one second late, and every receiver was logged
  a second after each change: the superseded TXT record that zeroconf keeps
  for one second after a cache flush was mistaken for the current one.
