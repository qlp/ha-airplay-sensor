{
  description = "AirPlay Sensor for Home Assistant - development environment";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { nixpkgs, ... }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      devShells = forAllSystems (
        pkgs:
        let
          inherit (pkgs) lib stdenv;
          python = pkgs.python314;
        in
        {
          default = pkgs.mkShell {
            packages = [
              python
              pkgs.uv
              pkgs.git
              pkgs.gh
              pkgs.jq
              pkgs.actionlint
              pkgs.shellcheck
              pkgs.nixfmt
            ];

            env = {
              # uv manages the Python packages; Nix provides the interpreter.
              UV_PYTHON = "${python}/bin/python3";
              UV_PYTHON_DOWNLOADS = "never";
              UV_PYTHON_PREFERENCE = "only-system";
            }
            // lib.optionalAttrs stdenv.hostPlatform.isLinux {
              # Prebuilt manylinux wheels (numpy, orjson, ...) need these at runtime.
              LD_LIBRARY_PATH = lib.makeLibraryPath [
                stdenv.cc.cc.lib
                pkgs.zlib
              ];
            };

            # Creates or updates the uv environment from uv.lock and activates
            # it. Set AIRPLAY_SENSOR_NO_SYNC=1 to keep an environment whose
            # packages were changed on purpose (scripts/use-ha-version.sh).
            shellHook = ''
              venv="''${UV_PROJECT_ENVIRONMENT:-.venv}"
              if [ -z "''${AIRPLAY_SENSOR_NO_SYNC:-}" ] && ! uv sync --frozen --quiet; then
                echo "uv sync failed; run 'uv sync --frozen' to see why." >&2
              fi
              if [ -f "$venv/bin/activate" ]; then
                source "$venv/bin/activate"
              fi
            '';
          };
        }
      );

      formatter = forAllSystems (pkgs: pkgs.nixfmt);
    };
}
