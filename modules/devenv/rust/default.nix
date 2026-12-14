_:
{
  lib,
  config,
  ...
}:
let
  cfg = config.nitropie.rust;
  featureArgs = lib.optionals (cfg.clippyFeatures != [ ]) [
    "--features"
    (lib.concatStringsSep "," cfg.clippyFeatures)
  ];
  targetArgs = lib.optional cfg.clippyAllTargets "--all-targets";
  denyArgs = lib.optionals cfg.clippyDenyWarnings [
    "--"
    "-D"
    "warnings"
  ];
in
{
  options.nitropie.rust = {
    clippyFeatures = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "Cargo features passed to cargo clippy in the pre-commit hook.";
    };
    clippyAllTargets = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Pass --all-targets to cargo clippy.";
    };
    clippyDenyWarnings = lib.mkOption {
      type = lib.types.bool;
      default = true;
      description = "Fail clippy on warnings (-D warnings).";
    };
  };

  config = {
    languages.rust.enable = true;

    git-hooks.hooks = {
      rustfmt.enable = lib.mkDefault true;
      clippy = {
        enable = lib.mkDefault true;
        entry = lib.mkForce (
          lib.concatStringsSep " " (
            [
              "cargo"
              "clippy"
            ]
            ++ targetArgs
            ++ featureArgs
            ++ denyArgs
          )
        );
        pass_filenames = false;
      };
    };
  };
}
