# Contributing to the docs

The documentation is written in English, in `docs/`. Other languages are gettext translations
in `po/<lang>.po`, never a copy of the Markdown.

After editing `docs/`, `SECURITY.md` or `RELEASING.md`:

```sh
scripts/docs/i18n.sh update
```

Translate the new and changed messages in `po/fr.po`, then check and build:

```sh
scripts/docs/i18n.sh check
scripts/docs/build.sh
```

The check fails on a missing or outdated translation, and on inline code, link targets, heading
identifiers or code blocks that differ from the English source. The tools and their versions
are listed in `scripts/docs/tools.versions`; `scripts/docs/i18n.sh install-tools` installs
mdBook and its helpers.

## Publication {#publication}

The `pages` workflow publishes the site to GitHub Pages when the documentation changes on
`main`; it can also be run by hand. It needs, once, `Settings > Pages > Source: GitHub Actions`.

The pages are built in `book/`. The changelog is not translated: it is written from the commit
messages.
