{
  description = "Shared devenv modules and quality checks for Nitropie repositories";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";
  };

  outputs =
    {
      self,
      nixpkgs,
    }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      eachSystem = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = eachSystem (pkgs: {
        check-comments = pkgs.callPackage ./pkgs/check-comments { };
        check-bead-refs = pkgs.callPackage ./pkgs/check-bead-refs { };
        check-enc = pkgs.callPackage ./pkgs/check-enc { };
      });

      checks = eachSystem (pkgs: {
        check-comments = self.packages.${pkgs.stdenv.hostPlatform.system}.check-comments;
        check-bead-refs = self.packages.${pkgs.stdenv.hostPlatform.system}.check-bead-refs;
        check-enc = self.packages.${pkgs.stdenv.hostPlatform.system}.check-enc;
      });

      devenvModules = rec {
        recommended = import ./modules/devenv/recommended { inherit self; };
        rust = import ./modules/devenv/rust { inherit self; };
        default = recommended;
      };
    };
}
