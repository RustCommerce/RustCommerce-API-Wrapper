#!/usr/bin/env bash
# Fetches the version of rustcommerce-book-kit pinned in book-kit.lock into
# book-kit/ (git-ignored), checks its SHA-256, then runs it:
#
#   scripts/book.sh fetch|build|serve|check|update|new LANG|stats|install-tools|tools
#
# This file is copied into each project and is the only part of the kit that is
# not updated automatically: keep it small.
#
# BOOK_KIT_ARCHIVE=<file.tar.gz>  use an already downloaded archive (same checksum)
# BOOK_KIT_DIR=<kit directory>    try a local checkout of the kit, unchecked
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
repository="${BOOK_KIT_REPOSITORY:-RustCommerce/rustcommerce-book-kit}"

die() {
  echo "error: $*" >&2
  exit 1
}

# Only a directory this script made may be replaced.
if [ -e book-kit ] && [ ! -f book-kit/.sha256 ]; then
  die "book-kit/ exists and was not created by this script: move it away"
fi

install_dir() {
  rm -rf book-kit
  mv "$1" book-kit
}

tmp=""
trap '[ -z "$tmp" ] || rm -rf "$tmp"' EXIT

if [ -n "${BOOK_KIT_DIR:-}" ]; then
  tmp="$(mktemp -d)"
  cp -R "$BOOK_KIT_DIR" "$tmp/kit"
  echo local >"$tmp/kit/.sha256"
  install_dir "$tmp/kit"
else
  [ -f book-kit.lock ] || die "book-kit.lock not found"
  version="$(sed -n 's/^BOOK_KIT_VERSION=//p' book-kit.lock | tr -d '\r')"
  sha="$(sed -n 's/^BOOK_KIT_SHA256=//p' book-kit.lock | tr -d '\r')"
  [ -n "$version" ] && [ -n "$sha" ] || die "book-kit.lock needs BOOK_KIT_VERSION and BOOK_KIT_SHA256"

  if [ "$(cat book-kit/.sha256 2>/dev/null || true)" != "$sha" ]; then
    tmp="$(mktemp -d)"
    name="book-kit-${version#v}.tar.gz"
    if [ -n "${BOOK_KIT_ARCHIVE:-}" ]; then
      cp "$BOOK_KIT_ARCHIVE" "$tmp/$name"
    else
      curl -fsSL --retry 3 -o "$tmp/$name" \
        "https://github.com/$repository/releases/download/$version/$name" ||
        die "cannot download $name"
    fi
    if command -v sha256sum >/dev/null; then
      got="$(sha256sum "$tmp/$name" | cut -d ' ' -f 1)"
    else
      got="$(shasum -a 256 "$tmp/$name" | cut -d ' ' -f 1)"
    fi
    [ "$got" = "$sha" ] || die "checksum mismatch for $name: expected $sha, got $got"
    mkdir "$tmp/kit"
    tar -xzf "$tmp/$name" -C "$tmp/kit"
    echo "$sha" >"$tmp/kit/.sha256"
    install_dir "$tmp/kit"
  fi
fi

[ -z "$tmp" ] || rm -rf "$tmp"
tmp=""
BOOK_ROOT="$root" exec bash book-kit/scripts/run.sh "$@"
