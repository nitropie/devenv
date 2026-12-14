{
  pkgs,
  bikeshed,
  ...
}:
{
  imports = [
    bikeshed.devenvModules.recommended
  ];

  packages = with pkgs; [
    python3
  ];

  git-hooks.hooks = {
    prettier = {
      enable = true;
      files = ".*\\.json$";
    };
  };

  enterTest = ''
    set -euo pipefail
    python3 pkgs/check-comments/check-comments-test.py
    python3 pkgs/check-bead-refs/check-bead-refs-test.py
    nix flake check --no-update-lock-file --print-build-logs
  '';
}
