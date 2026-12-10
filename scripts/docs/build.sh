#!/usr/bin/env bash
# Build the mdBook docs, one site per language: book/en (the English source)
# and book/<lang> for every po/<lang>.po, plus a book/index.html redirect.
# Translation workflow: scripts/docs/i18n.sh and docs/contributing-docs.md.
set -euo pipefail
cd "$(dirname "$0")/../.."

# The pinned mdBook tools (scripts/docs/tools.versions) and complete translations, or no build.
bash scripts/docs/i18n.sh check

rm -rf book

# DOCS_SITE_URL: where the site is served (GitHub Pages: /<repository>/), for its 404 page.
site="${DOCS_SITE_URL:-/}"
# Git Bash would rewrite this address into a Windows path.
export MSYS2_ENV_CONV_EXCL="MDBOOK_OUTPUT__HTML__SITE_URL"

MDBOOK_OUTPUT__HTML__SITE_URL="${site}en/" mdbook build -d book/en "$@"

for po in po/*.po; do
  lang="$(basename "$po" .po)"
  MDBOOK_BOOK__LANGUAGE="$lang" \
    MDBOOK_PREPROCESSOR__GETTEXT__PO_FILE="$po" \
    MDBOOK_OUTPUT__HTML__SITE_URL="${site}$lang/" \
    mdbook build -d "book/$lang" "$@"
done

cat > book/index.html <<'HTML'
<!doctype html>
<meta charset="utf-8">
<title>RustCommerce Python client</title>
<meta http-equiv="refresh" content="0; url=en/">
<script>
  // Prefer the browser's language when a translation exists.
  var l = (navigator.language || "en").slice(0, 2);
  location.replace(["fr"].indexOf(l) >= 0 ? l + "/" : "en/");
</script>
<a href="en/">English</a> · <a href="fr/">Français</a>
HTML

# Every internal link and #anchor must resolve in every language.
uv run scripts/docs/check_i18n.py links book
