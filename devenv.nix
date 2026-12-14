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
}
