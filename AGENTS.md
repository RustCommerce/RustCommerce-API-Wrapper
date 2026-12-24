# RustCommerce API Wrapper

A Python library, with a `rustcommerce` command, that talks to the RustCommerce platform over its
HTTP API.

## Layout

| Path | Content |
|---|---|
| `src/rustcommerce/` | The library; `cli.py` is the command line |
| `src/rustcommerce/catalog/` | Catalog as code, compatible with `rcom catalog` (extra `catalog`) |
| `tests/` | Tests, run against a fake server; recorded data in `tests/fixtures/` |
| `examples/` | Examples, ordered as a course; type-checked by CI |
| `docs/`, `po/` | Technical documentation and its translations |

## General

- Python 3.11 is the minimum (`requires-python`): do not use newer-only features. CI runs 3.11
  and 3.14, on Linux and Windows
- The code must be of professional quality, fully typed (`mypy --strict`)
- English is the language of the code, the comments and the commit messages
- Secure by design
- Privacy by design
- Do not call a subprocess (such as `rcom`)
- Keep the dependencies few; what only one feature needs is an optional extra

## Security and privacy

- Files, and what a server answers, are untrusted: confine paths, limit sizes, and drop control
  characters before printing
- Never print or log a credential or personal data
- A write to the server goes through the guard of a `protected` client; a preview writes nothing
- Never overwrite or delete on the server unless the caller asked for it

## Accounting

- Rigorously apply the strictest international accounting standards
- Never round, truncate or reinterpret an amount or a quantity silently: refuse what cannot be
  kept exactly
- Never compute money with binary floating point: use `decimal.Decimal`

## Compatibility with rcom

The catalog fingerprints, numbers and YAML scalars must match what `rcom` computes. The expected
values in `tests/test_catalog.py` were recorded from `rcom`: never change one to make a test pass.

## Documentation

- The technical docs (`docs/`, an mdBook) are written in **English**; other languages are gettext
  translations in `po/<lang>.po`, never a copy of the Markdown. Workflow, checks and conventions:
  [Contributing to the docs](docs/contributing-docs.md)
- After editing `docs/`, `SECURITY.md` or `RELEASING.md`: `bash scripts/book.sh update`, translate,
  then `bash scripts/book.sh check` and `bash scripts/book.sh build`
- The look and the scripts of the book belong to `rustcommerce-book-kit` (pinned in
  `book-kit.lock`): change them there

## Commits and releases

- [Conventional Commits](https://www.conventionalcommits.org/): they decide the next version
  ([RELEASING.md](RELEASING.md))
- `CHANGELOG.md` and the version are written by semantic-release: never edit them by hand

## Before finishing

Run what `.github/workflows/ci.yml` runs, which is the reference:

```sh
uv sync
uv run ruff check
uv run mypy
uv run mypy examples
uv run pytest
bash scripts/book.sh check
```

- A change of behaviour comes with a test
- Update the documentation if necessary
