# The page's tests' coverage, for Codecov: the same tests as
# nix/checks/page.nix, with Node's own coverage, written as lcov.info at the
# top of the output with paths relative to the checkout (page/...). CI
# uploads it with the Python side's coverage.xml (nix/coverage.nix); the
# check decides whether the tests pass.
{ pkgs, checkSource, ... }:
let
  # The page check's sources (nix/checks/page.nix).
  src = checkSource [
    ../page
    ../tests/js
    ../tests/data/version-comparison-tests.txt
  ];
in
pkgs.runCommand "nixkeeper-page-coverage" { nativeBuildInputs = [ pkgs.nodejs-slim ]; } ''
  mkdir -p $out
  cd ${src}
  # Only the page's files: the tests themselves aren't counted. A file no
  # test loads isn't in the report at all.
  node --test --experimental-test-coverage \
    --test-coverage-include='page/**' \
    --test-reporter=dot --test-reporter-destination=stdout \
    --test-reporter=lcov --test-reporter-destination=$out/lcov.info \
    'tests/js/*.test.mjs'
''
