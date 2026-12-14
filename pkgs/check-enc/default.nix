{
  lib,
  stdenvNoCC,
  makeWrapper,
  bash,
  yq-go,
  gnugrep,
}:
stdenvNoCC.mkDerivation {
  pname = "check-enc";
  version = "0.1.0";
  src = ./.;

  nativeBuildInputs = [ makeWrapper ];

  installPhase = ''
    runHook preInstall
    install -Dm755 check-enc.sh "$out/libexec/check-enc/check-enc.sh"
    makeWrapper "${bash}/bin/bash" "$out/bin/check-enc" \
      --add-flags "$out/libexec/check-enc/check-enc.sh" \
      --prefix PATH : "${
        lib.makeBinPath [
          yq-go
          gnugrep
        ]
      }"
    runHook postInstall
  '';

  meta = {
    description = "Verify SOPS-encrypted YAML files carry a sops metadata key";
    mainProgram = "check-enc";
  };
}
