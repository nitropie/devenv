{
  lib,
  stdenvNoCC,
  makeWrapper,
  python3,
  git,
}:
stdenvNoCC.mkDerivation {
  pname = "check-comments";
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
    python3 check-comments-test.py
    runHook postCheck
  '';

  installPhase = ''
    runHook preInstall
    install -Dm755 check-comments.py "$out/libexec/check-comments/check-comments.py"
    makeWrapper "${python3}/bin/python3" "$out/bin/check-comments" \
      --add-flags "$out/libexec/check-comments/check-comments.py" \
      --prefix PATH : "${lib.makeBinPath [ git ]}"
    runHook postInstall
  '';

  meta = {
    description = "Per-file comment count ratchet checker";
    mainProgram = "check-comments";
  };
}
