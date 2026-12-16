# The tests' coverage, for Codecov: nixkeeper's package built again, with
# its tests run under coverage.py instead of plain unittest. It writes
# coverage.xml (Cobertura) at the top of its output, with paths relative
# to the checkout (nixkeeper/...). CI uploads it; `nix flake check` stays
# what decides whether the tests pass.
{
  python3Packages,
  nixkeeper,
}:

nixkeeper.overridePythonAttrs (old: {
  pname = "nixkeeper-coverage";

  nativeCheckInputs = old.nativeCheckInputs ++ [ python3Packages.coverage ];

  # The same tests as the package's (unittestFlags), under coverage.py; its
  # settings are pyproject.toml's [tool.coverage.*].
  dontUseUnittestCheck = true;
  checkPhase = ''
    runHook preCheck
    coverage run -m unittest discover -s tests -t . -v
    coverage xml -o "$out/coverage.xml"
    coverage report --format=total | sed 's/^/Total coverage: /; s/$/%/'
    runHook postCheck
  '';
})
