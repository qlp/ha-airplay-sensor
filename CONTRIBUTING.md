# Contributing

Thanks for helping! Bug reports, device reports, and pull requests are all
welcome.

## Development environment

The repository pins every development tool in `uv.lock`.

**With Nix (recommended on NixOS):**

```sh
direnv allow        # or: nix develop
```

The flake provides Python 3.14, uv, actionlint, shellcheck, and nixfmt, and
runs `uv sync --frozen` to create `.venv`. CI runs its lint and test jobs
inside this same dev shell, so "passes locally under Nix" means "passes in
CI".

**Without Nix:** install [uv](https://docs.astral.sh/uv/) and run:

```sh
uv sync --frozen
```

## Checks

Run all of these before opening a pull request. CI runs the same ones.

```sh
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest            # needs at least 95% branch coverage
actionlint && shellcheck scripts/*.sh && nixfmt --check flake.nix   # Nix shell
```

To test against another supported Home Assistant series, use a separate
environment so your `.venv` stays untouched:

```sh
export UV_PROJECT_ENVIRONMENT=.venv-2026.10
export AIRPLAY_SENSOR_NO_SYNC=1   # stop the Nix shell re-syncing it to uv.lock
scripts/use-ha-version.sh 2026.10
uv run --no-sync pytest
```

CI also runs Home Assistant's `hassfest` and HACS validation. To run hassfest
locally:

```sh
docker run --rm -v "$PWD:/github/workspace:ro" ghcr.io/home-assistant/hassfest
```

## Layout

| Path                                              | Responsibility                                                         |
| ------------------------------------------------- | ---------------------------------------------------------------------- |
| `custom_components/airplay_sensor/protocol.py`    | Flag parsing, TXT decoding, identity matching. No Home Assistant imports. |
| `custom_components/airplay_sensor/discovery.py`   | Shared, reference-counted browser on Home Assistant's Zeroconf instance; expiry scheduling. |
| `custom_components/airplay_sensor/monitor.py`     | Follows one configured identity and pushes changes to its entity.      |
| `custom_components/airplay_sensor/config_flow.py` | User, zeroconf, and reconfigure flows.                                 |
| `custom_components/airplay_sensor/diagnostics.py` | Redacted diagnostics.                                                  |
| `tests/conftest.py`                               | A scriptable mDNS "network": a real zeroconf cache with a fake browser and a controllable clock. |

## Guidelines

- Keep protocol logic in `protocol.py`, free of Home Assistant imports, so it
  stays testable on its own.
- Never report `off` without valid flags. Missing or uncertain data means
  `unavailable`.
- Don't poll, and don't block the event loop. Browser callbacks must return
  immediately.
- Never close or reconfigure Home Assistant's shared Zeroconf instance.
- Update `strings.json` and `translations/en.json` together. A test checks
  that they match.
- Add tests with every behaviour change. Prefer the `network` fixture over
  mocking internals.
- Document user-visible changes in `CHANGELOG.md` under "Unreleased".

## Device reports

The most valuable contribution needs no code: work through the
[real-device checklist](docs/real-device-checklist.md) on your receiver and
file a device report.
