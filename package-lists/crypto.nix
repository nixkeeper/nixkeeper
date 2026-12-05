# Cryptographic libraries relevant to nixpkgs and NixOS, as inventoried in
# https://github.com/NixOS/nixpkgs/issues/598096 (the move to post-quantum
# cryptography), with the Sequoia tools from its comments: their versions,
# update PRs, CVEs and builds, kept current here; the issue keeps what only
# people can say (PQC support, EOL dates, maintenance state). Not in nixpkgs
# yet, to add once they are: gnupg_2_5, leancrypto.
[
  # keep-sorted start
  "age"
  "age-plugin-yubikey"
  "aws-lc"
  "boringssl"
  "gnupg"
  "gnutls"
  "libgcrypt"
  "libressl"
  "libressl_4_3"
  "libssh"
  "libssh2"
  "mbedtls"
  "mbedtls_4"
  "ntbtls"
  "openssh"
  "openssl"
  "openssl_4_1"
  "openssl_legacy"
  "openssl_oqs"
  "rage"
  "sequoia-chameleon-gnupg"
  "sequoia-git"
  "sequoia-sop"
  "sequoia-sq"
  "sequoia-sqv"
  "sequoia-wot"
  # keep-sorted end
]
