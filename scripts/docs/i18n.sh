#!/usr/bin/env bash
# Translation workflow for the mdBook docs (English is the source language).
#
#   scripts/docs/i18n.sh update   re-extract po/messages.pot from docs/ and merge
#                                 it into every po/<lang>.po
#   scripts/docs/i18n.sh new LANG start a new translation (po/LANG.po)
#   scripts/docs/i18n.sh check    fail on fuzzy/untranslated messages, on code
#                                 spans or links that differ from the source
#   scripts/docs/i18n.sh stats    translation progress per language
#   scripts/docs/i18n.sh install-tools   install the pinned mdBook tools
#   scripts/docs/i18n.sh tools    fail unless the installed tools are the pinned ones
#
# Needs: mdbook and mdbook-i18n-helpers at the versions pinned in
# scripts/docs/tools.versions (the single source; `install-tools` installs them,
# and this script refuses to run with others) and GNU gettext (msgmerge, msginit,
# msgfmt). See docs/contributing-docs.md.
set -euo pipefail
cd "$(dirname "$0")/../.."

# shellcheck disable=SC1091
. scripts/docs/tools.versions
# A file saved with CRLF line endings must not turn into "0.5.4\r" and fail every
# comparison below.
MDBOOK_VERSION="${MDBOOK_VERSION%$'\r'}"
MDBOOK_I18N_HELPERS_VERSION="${MDBOOK_I18N_HELPERS_VERSION%$'\r'}"
GETTEXT_VERSION="${GETTEXT_VERSION%$'\r'}"

# Another extractor version turns the same paragraph into another message, which
# would flag every translation fuzzy: refuse rather than rewrite po/<lang>.po.
# `mdbook-i18n-helpers` has no `--version`: it is read from `cargo install --list`
# when cargo installed it (a copy installed another way is not checked).
verify_tools() {
  local have
  have="$(mdbook --version 2>/dev/null | awk '{print $2}')"
  have="${have#v}"
  if [ "$have" != "$MDBOOK_VERSION" ]; then
    echo "error: mdbook ${have:-not found}, scripts/docs/tools.versions pins $MDBOOK_VERSION" >&2
    echo "       run: scripts/docs/i18n.sh install-tools" >&2
    exit 1
  fi
  have=""
  if command -v cargo >/dev/null; then
    have="$(cargo install --list 2>/dev/null | sed -n 's/^mdbook-i18n-helpers v\([^ :]*\).*/\1/p')"
  fi
  if [ -z "$have" ]; then
    # Fail closed: a copy this script cannot identify is exactly the case it
    # exists to catch. DOCS_I18N_UNVERIFIED_HELPERS=1 accepts it knowingly.
    if [ "${DOCS_I18N_UNVERIFIED_HELPERS:-}" = "1" ]; then
      echo "warning: mdbook-i18n-helpers not listed by 'cargo install --list': version not verified" >&2
      return 0
    fi
    echo "error: cannot verify mdbook-i18n-helpers (not installed through cargo, or no cargo), scripts/docs/tools.versions pins $MDBOOK_I18N_HELPERS_VERSION" >&2
    echo "       run: scripts/docs/i18n.sh install-tools" >&2
    echo "       or accept an unverified copy: DOCS_I18N_UNVERIFIED_HELPERS=1" >&2
    exit 1
  fi
  if [ "$have" != "$MDBOOK_I18N_HELPERS_VERSION" ]; then
    echo "error: mdbook-i18n-helpers $have, scripts/docs/tools.versions pins $MDBOOK_I18N_HELPERS_VERSION" >&2
    echo "       run: scripts/docs/i18n.sh install-tools" >&2
    exit 1
  fi
}

# gettext installed by winget lands outside PATH in Git Bash.
if ! command -v msgmerge >/dev/null && [ -n "${LOCALAPPDATA:-}" ] && command -v cygpath >/dev/null; then
  for d in "$(cygpath -u "$LOCALAPPDATA")/Programs/gettext-iconv/bin" "/c/Program Files/gettext-iconv/bin"; do
    [ -d "$d" ] && PATH="$PATH:$d"
  done
fi

# The pinned GNU gettext. `update` and `new` write po/<lang>.po, and msgmerge's
# fuzzy matching and header handling differ between releases, so they refuse
# another version (`strict`); `check` only reads, so it warns (the CI runner's
# package manager decides which release it gets). Output is unwrapped
# (--no-wrap) so that line breaking no longer depends on the release.
verify_gettext() {
  local mode="$1" have
  have="$(msgmerge --version 2>/dev/null | head -n 1 | awk '{print $NF}' | tr -d '\r')"
  if [ "$have" = "$GETTEXT_VERSION" ]; then
    return 0
  fi
  if [ "$mode" = "strict" ]; then
    echo "error: GNU gettext ${have:-not found}, scripts/docs/tools.versions pins $GETTEXT_VERSION" >&2
    echo "       Windows: winget install mlocati.GetText; macOS: brew install gettext" >&2
    exit 1
  fi
  echo "warning: GNU gettext ${have:-not found}, scripts/docs/tools.versions pins $GETTEXT_VERSION (check only reads, continuing)" >&2
}

# No `#:` location lines (--no-location everywhere): mdbook-i18n-helpers writes
# the source files with the separator of the system it runs on (`docs\file.md` on
# Windows, `docs/file.md` elsewhere), so the same docs would give a different
# po/<lang>.po on each platform and `update` would rewrite every line. They only
# said where a message came from, which a search for it in docs/ answers too.

# msgmerge stamps `POT-Creation-Date` with the time of each extraction, so two
# identical runs would never leave the same file. Keep the header constant: the
# date says nothing a reviewer needs, and `update` stays idempotent.
freeze_date() {
  # No `sed -i`: GNU and BSD (macOS) sed disagree on its argument, so write a
  # temporary file next to the target and move it over.
  local tmp="$1.tmp"
  sed 's/^"POT-Creation-Date: .*\\n"$/"POT-Creation-Date: YEAR-MO-DA HO:MI+ZONE\\n"/' "$1" >"$tmp"
  mv "$tmp" "$1"
}

extract() {
  MDBOOK_OUTPUT='{"xgettext": {"pot-file": "messages.pot"}}' \
    mdbook build -d po >/dev/null
}

case "${1:-}" in
  install-tools)
    cargo install --locked "mdbook@${MDBOOK_VERSION}" \
      "mdbook-i18n-helpers@${MDBOOK_I18N_HELPERS_VERSION}"
    ;;
  tools)
    verify_tools
    verify_gettext strict
    echo "mdbook $MDBOOK_VERSION, mdbook-i18n-helpers $MDBOOK_I18N_HELPERS_VERSION, gettext $GETTEXT_VERSION: ok"
    ;;
  update)
    verify_tools
    verify_gettext strict
    extract
    for po in po/*.po; do
      msgmerge --update --no-wrap --backup=none --no-location --quiet "$po" po/messages.pot
      freeze_date "$po"
      echo "updated $po"
    done
    ;;
  new)
    lang="${2:?usage: scripts/docs/i18n.sh new LANG}"
    verify_tools
    verify_gettext strict
    extract
    msginit --no-wrap -i po/messages.pot -l "$lang" -o "po/$lang.po" --no-translator
    msgmerge --update --no-wrap --backup=none --no-location --quiet "po/$lang.po" po/messages.pot
    freeze_date "po/$lang.po"
    ;;
  check)
    verify_tools
    verify_gettext warn
    extract
    status=0
    for po in po/*.po; do
      msgfmt --check --statistics -o /dev/null "$po" || status=1
      msgmerge --quiet --no-location -o /dev/null "$po" po/messages.pot
    done
    uv run scripts/docs/check_i18n.py "$@" || status=1
    exit "$status"
    ;;
  stats)
    for po in po/*.po; do
      echo "$po: $(msgfmt --statistics -o /dev/null "$po" 2>&1)"
    done
    ;;
  *)
    sed -n '2,15p' "$0"
    exit 2
    ;;
esac
