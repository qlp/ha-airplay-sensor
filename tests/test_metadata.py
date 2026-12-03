"""Keep manifest, HACS metadata, translations, and CI in agreement."""

from __future__ import annotations

import json
from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).parent.parent
INTEGRATION = ROOT / "custom_components" / "airplay_sensor"


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def test_versions_agree() -> None:
    manifest = load(INTEGRATION / "manifest.json")
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert manifest["version"] == pyproject["project"]["version"]


def test_translations_match_strings() -> None:
    assert load(INTEGRATION / "strings.json") == load(
        INTEGRATION / "translations" / "en.json"
    )


def test_supported_series_agree() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    matrix = re.search(r"ha: \[([^\]]+)\]", ci)
    assert matrix
    series = [s.strip().strip('"') for s in matrix.group(1).split(",")]
    assert len(series) == 3
    script = (ROOT / "scripts" / "use-ha-version.sh").read_text()
    for item in series:
        assert f"  {item})" in script
    assert load(ROOT / "hacs.json")["homeassistant"] == f"{series[0]}.0"


def test_manifest_shape() -> None:
    manifest = load(INTEGRATION / "manifest.json")
    assert manifest["domain"] == "airplay_sensor"
    assert manifest["name"] == "AirPlay Sensor"
    assert manifest["config_flow"] is True
    assert manifest["iot_class"] == "local_push"
    assert manifest["requirements"] == []
    assert manifest["zeroconf"] == ["_airplay._tcp.local."]
    # hassfest: domain and name first, the rest sorted.
    keys = list(manifest)
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])
