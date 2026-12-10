#!/usr/bin/env bash
# Called by semantic-release: writes the new version and builds what PyPI will receive.
#   scripts/release-prepare.sh 1.2.3
set -euo pipefail
cd "$(dirname "$0")/.."

version="${1:?usage: release-prepare.sh <version>}"
if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "refusing the version '$version'" >&2
  exit 1
fi

printf '__version__ = "%s"\n' "$version" >src/rustcommerce/_version.py
rm -rf dist
uv build

# Both files must carry that very version.
test -f "dist/rustcommerce-$version-py3-none-any.whl"
test -f "dist/rustcommerce-$version.tar.gz"
