# nitropie/devenv

Shared [devenv](https://devenv.sh) modules and quality check scripts used across Nitropie repositories.

## Packages

- `check-comments`: Per-file comment count ratchet checker (`--baseline`, `--skip-prefix`, `--tighten`, `--init-baseline`).
- `check-bead-refs`: Rejects issue-tracker bead IDs and parenthesised shorthand in source and config files
  (`--prefix`, `--exclude-prefix`, `--exclude-file`).
- `check-enc`: Verifies SOPS-encrypted `.sec.yaml` files carry a `sops` metadata key.

## Devenv modules

- `devenvModules.recommended` (also `devenvModules.default`): Installs `check-comments`, `check-bead-refs`, and
  `check-enc` CLI wrappers and pre-commit hooks, plus JSON formatting via `prettier`.
- `devenvModules.rust`: Enables the Rust toolchain (`languages.rust.enable`) with `rustfmt` and `clippy` pre-commit hooks.

### Usage

In `devenv.yaml`:

```yaml
inputs:
  nitropie-devenv:
    url: github:nitropie/devenv
    inputs:
      nixpkgs:
        follows: nixpkgs
```

In `devenv.nix`:

```nix
{ inputs, ... }:
{
  imports = [
    inputs.nitropie-devenv.devenvModules.recommended
    inputs.nitropie-devenv.devenvModules.rust
  ];
}
```
