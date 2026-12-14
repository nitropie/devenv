{
  lib,
  stdenvNoCC,
  makeWrapper,
  python3,
  git,
}:
stdenvNoCC.mkDerivation {
  pname = "check-bead-refs";
  version = "0.1.0";
  src = ./.;

  nativeBuildInputs = [ makeWrapper ];
  nativeCheckInputs = [
    python3
    git
  ];

  doCheck = true;
  checkPhase = ''
    runHook preCheck
    python3 check-bead-refs-test.py
    runHook postCheck
  '';

  installPhase = ''
    runHook preInstall
    install -Dm755 check-bead-refs.py "$out/libexec/check-bead-refs/check-bead-refs.py"
    install -Dm644 bead-ref-corpus.json "$out/libexec/check-bead-refs/bead-ref-corpus.json"
    makeWrapper "${python3}/bin/python3" "$out/bin/check-bead-refs" \
      --add-flags "$out/libexec/check-bead-refs/check-bead-refs.py" \
      --prefix PATH : "${lib.makeBinPath [ git ]}"
    runHook postInstall
  '';

  meta = {
    description = "Reject issue tracker bead references in source and config files";
    mainProgram = "check-bead-refs";
  };
}
