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


def _keys(data: object, prefix: str = "") -> set[str]:
    if not isinstance(data, dict):
        return {prefix}
    return {k for key, value in data.items() for k in _keys(value, f"{prefix}{key}.")}


def _placeholders(data: object) -> set[str]:
    if isinstance(data, dict):
        return {p for value in data.values() for p in _placeholders(value)}
    return set(re.findall(r"\{(\w+)\}", str(data)))


def test_other_translations_are_complete() -> None:
    source = load(INTEGRATION / "strings.json")
    for path in (INTEGRATION / "translations").glob("*.json"):
        translation = load(path)
        assert _keys(translation) == _keys(source), path.name
        for key in _keys(source):
            parts = key.rstrip(".").split(".")
            src, dst = source, translation
            for part in parts:
                src, dst = src[part], dst[part]
            assert _placeholders(src) == _placeholders(dst), f"{path.name}: {key}"
