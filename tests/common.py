"""Import test helpers from whichever Home Assistant harness is installed.

Home Assistant 2026.11+ ships ``pytest-homeassistant``. For 2026.10 CI uses
the community ``pytest-homeassistant-custom-component`` it replaced.
"""

try:
    from pytest_homeassistant.common import (
        MockConfigEntry,
        async_fire_time_changed,
        mock_restore_cache,
    )
except ImportError:  # pragma: no cover - Home Assistant 2026.10
    from pytest_homeassistant_custom_component.common import (  # type: ignore[no-redef]
        MockConfigEntry,
        async_fire_time_changed,
        mock_restore_cache,
    )

__all__ = ["MockConfigEntry", "async_fire_time_changed", "mock_restore_cache"]
