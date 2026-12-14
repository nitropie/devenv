{ self }:
{
  pkgs,
  lib,
  config,
  ...
}:
let
  cfg = config.nitropie;
  system = pkgs.stdenv.hostPlatform.system;
  pkgSet = self.packages.${system};

  commentArgs = [
    "--baseline"
    cfg.checkComments.baseline
  ]
  ++ lib.concatMap (p: [
    "--skip-prefix"
    p
  ]) cfg.checkComments.skipPrefixes;

  beadArgs =
    lib.concatMap (p: [
      "--exclude-prefix"
      p
    ]) cfg.checkBeadRefs.excludePrefixes
    ++ lib.concatMap (f: [
      "--exclude-file"
      f
    ]) cfg.checkBeadRefs.excludeFiles;
in
{
  options.nitropie = {
    checkComments = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Enable the check-comments CLI wrapper and pre-commit hook.";
      };
      baseline = lib.mkOption {
        type = lib.types.str;
        default = "hack/comment-baseline.json";
        description = "Repository-relative path to the comment count baseline JSON.";
      };
      files = lib.mkOption {
        type = lib.types.str;
        default = "\\.(rs|c|cc|cpp|cxx|h|hh|hpp|py|nix|sh|bash|zsh)$";
        description = "Regex matching files checked by the check-comments git hook.";
      };
      excludes = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ "^deps/" ];
        description = "Regex patterns excluded from the check-comments git hook.";
      };
      skipPrefixes = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ ];
        description = "Additional repo-relative path prefixes skipped in --all mode.";
      };
    };

    checkBeadRefs = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Enable the check-bead-refs CLI wrapper and pre-commit hook.";
      };
      files = lib.mkOption {
        type = lib.types.str;
        default = "\\.(rs|c|cc|cpp|cxx|h|hh|hpp|py|nix|sh|bash|zsh|json)$";
        description = "Regex matching files checked by the check-bead-refs git hook.";
      };
      excludes = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ "^deps/" ];
        description = "Regex patterns excluded from the check-bead-refs git hook.";
      };
      excludePrefixes = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ ];
        description = "Additional repo-relative path prefixes excluded by check-bead-refs.";
      };
      excludeFiles = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ ];
        description = "Additional repo-relative file paths excluded by check-bead-refs.";
      };
    };

    checkEnc = {
      enable = lib.mkOption {
        type = lib.types.bool;
        default = true;
        description = "Enable the check-enc CLI wrapper and pre-commit hook.";
      };
      files = lib.mkOption {
        type = lib.types.str;
        default = ".*\\.sec\\.yaml$";
        description = "Regex matching SOPS-encrypted YAML files checked by check-enc.";
      };
    };
  };

  config = {
    scripts =
      lib.optionalAttrs cfg.checkComments.enable {
        check-comments.exec = ''
          exec ${lib.getExe pkgSet.check-comments} ${lib.escapeShellArgs commentArgs} "$@"
        '';
      }
      // lib.optionalAttrs cfg.checkBeadRefs.enable {
        check-bead-refs.exec = ''
          exec ${lib.getExe pkgSet.check-bead-refs} ${lib.escapeShellArgs beadArgs} "$@"
        '';
      }
      // lib.optionalAttrs cfg.checkEnc.enable {
        check-enc.exec = ''
          exec ${lib.getExe pkgSet.check-enc} "$@"
        '';
      };

    git-hooks.hooks = {
      prettier = {
        enable = lib.mkDefault true;
        files = lib.mkDefault ".*\\.json$";
      };

      check-enc = lib.mkIf cfg.checkEnc.enable {
        enable = true;
        entry = "check-enc";
        pass_filenames = true;
        files = cfg.checkEnc.files;
      };

      check-comments = lib.mkIf cfg.checkComments.enable {
        enable = true;
        entry = "check-comments";
        pass_filenames = true;
        files = cfg.checkComments.files;
        excludes = cfg.checkComments.excludes;
      };

      check-bead-refs = lib.mkIf cfg.checkBeadRefs.enable {
        enable = true;
        entry = "check-bead-refs";
        pass_filenames = true;
        files = cfg.checkBeadRefs.files;
        excludes = cfg.checkBeadRefs.excludes;
      };
    };
  };
}
