# AGENTS.md

## What this is

A Home Assistant custom integration (`custom_components/airplay_sensor`) that
reports whether an AirPlay 2 receiver (HomePod, Apple TV, …) has an active
session. It reads the `flags` TXT field of `_airplay._tcp` mDNS announcements
(bits `0x800` or `0x20000`, rule from scosman/airplay-music-watcher) via
Home Assistant's shared Zeroconf instance. No polling, no sockets of its own.
Sensor states: `on` (session bit set), `off` (valid flags, no bit),
`unavailable` (no valid advertisement or unreadable flags — never a guess).

## Commands

Dev shell: `direnv allow` or `nix develop` (Python 3.14 + uv, pinned by
flake.lock and uv.lock). Without Nix: `uv sync --frozen`.

```sh
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest            # 95% branch coverage enforced
actionlint && shellcheck scripts/*.sh && nixfmt --check flake.nix
```

Test against another supported HA series (latest three, 2026.10–2026.12):

```sh
export UV_PROJECT_ENVIRONMENT=.venv-2026.10 AIRPLAY_SENSOR_NO_SYNC=1
scripts/use-ha-version.sh 2026.10
uv run --no-sync pytest
```

## Layout

| File | Role |
| --- | --- |
| `protocol.py` | Flag parsing, TXT decoding, receiver identity/matching. **No Home Assistant imports** — keep it that way. |
| `discovery.py` | Shared reference-counted browser on HA's Zeroconf; expiry scheduling. |
| `monitor.py` | Tracks one configured receiver identity, pushes changes to its entity. |
| `config_flow.py` | User, zeroconf-discovery, and reconfigure flows. |
| `binary_sensor.py` / `diagnostics.py` | The entity and redacted diagnostics. |
| `tests/conftest.py` | `network` fixture: a scriptable mDNS network (real zeroconf cache, fake browser, frozen clock). Prefer it over mocking internals. |
| `scripts/use-ha-version.sh` | Swap the HA test dependency per supported series. |

## Rules the repo enforces or cares about

- `strings.json` and `translations/en.json` must match (a test checks it;
  Dutch also exists in `translations/nl.json`).
- Never report `off` from missing/unreadable data → `unavailable`.
- Don't poll; browser callbacks must return immediately; never close or
  reconfigure HA's shared Zeroconf.
- Supported HA series must stay in sync across `scripts/use-ha-version.sh`,
  the CI matrix, `hacs.json`, README (checked by `tests/test_metadata.py`).
- Document user-visible changes in `CHANGELOG.md` under "Unreleased".
- Version in `manifest.json` + `pyproject.toml`; release steps in `RELEASING.md`.

Further detail: `CONTRIBUTING.md`, `README.md`, `docs/real-device-checklist.md`.