# Every page file is loaded by some test, or listed in tests/js/untested.txt
# as not yet: a new file without tests can't go unnoticed. "Loaded" is what
# the coverage run saw (nix/page-coverage.nix), so a file a test only loads
# through another module counts.
{
  pkgs,
  checkSource,
  pageCoverage,
  ...
}:
let
  src = checkSource [
    ../../page
    ../../tests/js/untested.txt
  ];
in
pkgs.runCommand "nixkeeper-page-untested" { } ''
  # Every .js file under page/, subfolders too (the package ships them all),
  # as paths without page/ and .js.
  (cd ${src}/page && find . -name '*.js' -type f) | sed 's#^\./##; s/\.js$//' | sort > all
  sed -n 's#^SF:page/\(.*\)\.js$#\1#p' ${pageCoverage}/lcov.info | sort -u > loaded
  sed -n 's/^\([^#[:space:]][^[:space:]]*\)\.js[[:space:]]*$/\1/p' ${src}/tests/js/untested.txt | sort -u > listed
  comm -23 all loaded > untested
  failed=
  for name in $(comm -23 untested listed); do
    echo "page/$name.js: no test loads it. Add a test (tests/js/), or list $name.js in tests/js/untested.txt."
    failed=1
  done
  for name in $(comm -13 untested listed); do
    echo "tests/js/untested.txt: $name.js is loaded by a test now, or gone: take it off the list."
    failed=1
  done
  [ -z "$failed" ]
  touch $out
''
