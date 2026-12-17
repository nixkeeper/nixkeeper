# The browser audit (tests/browser/audit.mjs): the page's views in headless
# Chromium, at a phone's size and a desktop's, with a screenshot of each;
# it fails on exceptions, console errors, failed requests to the site,
# views stuck loading or showing an error, phone overflow and dead links.
#
# `script` audits the page from this flake (its own copy of page/) with the
# sample data (tests/browser/fixture.py) by default, or a live site with
# --url; `check` runs it in a build (Linux: CI runs it, as the VM test).
# Playwright and Chromium come from nixpkgs: no npm.
{
  pkgs,
  lib,
  checkSource,
  ...
}:
let
  src = checkSource [
    ../page
    ../nixkeeper
    ../tests/__init__.py
    ../tests/browser
    ../docs/data.md # the data's description: the writer checks the data with it
  ];
  python = pkgs.python3.withPackages (ps: [ ps.brotli ]);
  script = pkgs.writeShellApplication {
    name = "nixkeeper-browser-audit";
    runtimeInputs = [
      python
      pkgs.nodejs-slim
      pkgs.coreutils
    ];
    text = ''
      # nixkeeper-browser-audit [--url <site>] [--out <folder>]
      #   without --url: this flake's page, with the sample data, served on a
      #   free port of 127.0.0.1 for the time of the audit.
      url="" out=browser-audit
      while [ $# -gt 0 ]; do
        case "$1" in
          --url) url=$2; shift 2 ;;
          --out) out=$2; shift 2 ;;
          *) echo "usage: nixkeeper-browser-audit [--url <site>] [--out <folder>]" >&2; exit 2 ;;
        esac
      done
      export NODE_PATH=${pkgs.playwright-test}/lib/node_modules
      export PLAYWRIGHT_BROWSERS_PATH=${pkgs.playwright-driver.browsers-chromium}
      export PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS=true
      ${lib.optionalString pkgs.stdenv.hostPlatform.isLinux ''
        export FONTCONFIG_FILE=${pkgs.makeFontsConf { fontDirectories = [ pkgs.dejavu_fonts ]; }}
      ''}
      if [ -z "$url" ]; then
        work=$(mktemp -d)
        cd ${src}
        python3 -m tests.browser.fixture "$work/data"
        python3 -c '
      import sys
      from nixkeeper import page
      server = page.server(0, "127.0.0.1", page="page", data=sys.argv[1])
      print(server.server_address[1], flush=True)
      server.serve_forever()
      ' "$work/data" > "$work/port" 2> "$work/server.log" &
        server=$!
        trap 'kill "$server" 2>/dev/null; rm -rf "$work"' EXIT
        for _ in $(seq 50); do [ -s "$work/port" ] && break; sleep 0.1; done
        url="http://127.0.0.1:$(cat "$work/port")/"
        cd - > /dev/null
      fi
      node ${src}/tests/browser/audit.mjs --url "$url" \
        --views ${src}/tests/browser/views.txt --out "$out"
    '';
  };
in
{
  inherit script;
  check = pkgs.runCommand "nixkeeper-browser-audit" { } ''
    export HOME=$TMPDIR
    ${lib.getExe script} --out $out
  '';
}
