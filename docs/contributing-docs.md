# Contributing to the docs

The documentation is written in English, in `docs/`. Other languages are gettext translations
in `po/<lang>.po`, never a copy of the Markdown.

After editing `docs/`, `SECURITY.md` or `RELEASING.md`:

```sh
bash scripts/book.sh update
```

Translate the new and changed messages in `po/fr.po`, then check and build:

```sh
bash scripts/book.sh check
bash scripts/book.sh build
```

The check fails on a missing or outdated translation, and on inline code, link targets, heading
identifiers or code blocks that differ from the English source.

## The shared kit {#kit}

The look of the book, its scripts and the tool versions come from
[rustcommerce-book-kit](https://github.com/RustCommerce/rustcommerce-book-kit), shared by the
RustCommerce projects: change them there. `scripts/book.sh` downloads the release pinned in
`book-kit.lock` into `book-kit/`, which is never committed, and checks its SHA-256. Renovate
updates the pin.

`bash scripts/book.sh install-tools` installs mdBook and its helpers, and
`bash scripts/book.sh serve` previews the English book.

## Publication {#publication}

The `pages` workflow publishes the site to GitHub Pages when the documentation changes on
`main`; it can also be run by hand. It needs, once, `Settings > Pages > Source: GitHub Actions`.

The pages are built in `book/`. The changelog is not translated: it is written from the commit
messages.
