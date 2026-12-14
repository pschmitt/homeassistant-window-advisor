{
  description = "Home Assistant custom component: Window Advisor";

  inputs.nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      forAllSystems = nixpkgs.lib.genAttrs [
        "x86_64-linux"
        "aarch64-linux"
      ];
    in
    {
      # pkgs.home-assistant-custom-components.window_advisor
      overlays.default = final: prev: {
        home-assistant-custom-components = prev.home-assistant-custom-components // {
          window_advisor = final.callPackage ./nix/package.nix { };
        };
      };

      packages = forAllSystems (
        system:
        let
          pkgs = nixpkgs.legacyPackages.${system};
        in
        {
          window_advisor = pkgs.callPackage ./nix/package.nix { };
          default = self.packages.${system}.window_advisor;
        }
      );

      formatter = forAllSystems (system: nixpkgs.legacyPackages.${system}.nixfmt);
    };
}
