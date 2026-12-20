# Releasing

A release is started by hand and does everything else: the version number comes from the
commit messages, then the changelog, the tag, the GitHub release and PyPI.

## One-time setup

1. **PyPI** (Account > Publishing > "Add a pending publisher"):
   | Field | Value |
   |---|---|
   | PyPI project name | `rustcommerce` |
   | Owner | `RustCommerce` |
   | Repository | `RustCommerce-API-Wrapper` |
   | Workflow | `release.yml` |
   | Environment | `pypi` |

   No API token is needed or stored. A pending publisher does not reserve the name: the
   first release claims it.
2. **GitHub** (Settings > Environments): create `pypi`, restrict it to `main`, and require
   a reviewer if publishing should wait for an approval.
3. If `main` is protected, let GitHub Actions push the release commit.

## Commit messages

[Conventional Commits](https://www.conventionalcommits.org/) decide the next version:

| Message | Release |
|---|---|
| `fix: ...`, `perf: ...` | patch (1.0.1) |
| `feat: ...` | minor (1.1.0) |
| `feat!: ...` or a `BREAKING CHANGE:` footer | major (2.0.0) |
| `docs:`, `test:`, `chore:`, `ci:` | none |

The first release is **1.0.0**, whatever `_version.py` says: semantic-release starts there.
To start lower, tag the starting point first (`git tag v0.1.0 <commit> && git push --tags`).

## Release

GitHub > Actions > **release** > Run workflow, on `main`. Tick **dry run** to only see the
next version.

The jobs run in order: checks, then version, changelog, tag and GitHub release, then
publication to PyPI.

If only the publication fails, re-run the **failed job** (not the whole workflow): the tag
already exists and the built files are kept with the run.
