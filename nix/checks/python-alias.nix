# prs_digest.PYTHON_ALIAS names the set python3Packages points to in the
# pinned nixpkgs. When an update of nixpkgs changes its default Python, this
# fails until PYTHON_ALIAS follows. (Not a unit test: the package's build runs
# those with whichever nixpkgs its user has.)
{ pkgs, checkSource, ... }:
let
  src = checkSource [ ../../nixkeeper ];
in
pkgs.runCommand "nixkeeper-python-alias"
  { nativeBuildInputs = [ (pkgs.python3.withPackages (ps: [ ps.brotli ])) ]; }
  ''
    cd ${src}
    python3 - <<'EOF'
    import sys

    from nixkeeper.sources.prs_digest import PYTHON_ALIAS

    default = f"python{sys.version_info.major}{sys.version_info.minor}packages."
    if PYTHON_ALIAS[1] != default:
        sys.exit(f"prs_digest.PYTHON_ALIAS is {PYTHON_ALIAS[1]}, nixpkgs' is {default}")
    EOF
    touch $out
  ''
