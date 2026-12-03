# Release checklist

## Every release

- [ ] `main` is green in CI, including hassfest and HACS validation.
- [ ] Check the latest scheduled "Home Assistant dev" run for upcoming breakage.
- [ ] Choose the version (semantic versioning). Set it in **both**
      `pyproject.toml` and `custom_components/airplay_sensor/manifest.json`;
      `tests/test_metadata.py` enforces that they match.
- [ ] Move the "Unreleased" notes in `CHANGELOG.md` under the new version and
      date. Call out breaking changes and new minimum versions.
- [ ] Update the "Supported devices" table in `README.md` with newly
      validated hardware.
- [ ] Run `uv lock --check`, then all checks from `CONTRIBUTING.md`.
- [ ] Commit, then tag `vX.Y.Z` and push the tag.
- [ ] Create a GitHub release from the tag, with the changelog section as
      notes. HACS installs from releases.
- [ ] Install the release through HACS on a test instance; check that the
      sensors load.

## When Home Assistant ships a new monthly release

Support covers the latest three monthly series.

- [ ] Add the new series to `scripts/use-ha-version.sh`. It installs
      `pytest-homeassistant==<version>`, which pins the matching
      `homeassistant`. Drop the oldest series.
- [ ] Update the matrix in `.github/workflows/ci.yml`.
- [ ] Set `hacs.json` `homeassistant` to the oldest supported series
      (`YYYY.M.0`).
- [ ] Bump `pytest-homeassistant` in `pyproject.toml` to the newest release,
      then run `uv lock`.
- [ ] Update "Requirements" in `README.md`.
- [ ] Run `pytest` for every series. `tests/test_metadata.py` checks that the
      matrix, script, and `hacs.json` agree.

## First publication (one time)

- [ ] Push to `github.com/qlp/ha-airplay-sensor`. Set the repository
      description and topics (`home-assistant`, `hacs`, `airplay`,
      `homeassistant-custom-component`) and enable issues. HACS validation
      checks all of these.
- [ ] Publish the first release.
- [ ] Optionally submit the repository to the
      [HACS default list](https://hacs.xyz/docs/publish/include). That's a
      separate review process.
