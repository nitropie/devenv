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
    yq-go
  ];

  git-hooks.hooks = {
    prettier = {
      enable = true;
      files = ".*\\.json$";
    };
  };
}
