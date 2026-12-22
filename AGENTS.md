# Agent instructions

Gossnab serves CLIProxyAPI's model catalogs with newly released models added. The code and its tests are the source of truth.

Comments and test names refer to rules such as `CDX-12` or section 15.3. They come from the [design specification](https://github.com/edbfi/gossnab/blob/b05869e1c583e9c7e567a7d4f2a8b0f9e7f5ca64071db7424c3892e60e23474f/docs/specification.md), which is kept in the history only and no longer updated. Look a rule up there before changing what it covers, and explain a deviation in the PR.

## Structure

- One responsibility per module, stated in one sentence in its docstring. No god files: look for a second responsibility at about 300 lines; 500 is the limit.
- Names say what a module is about. No `utils`, `helpers`, `common`, `misc`, `core`, `base`, `shared` or `lib`.
- Code lives in packages, one level deep. Imports go one way: `catalog` ← `config` ← `sources` ← `additions`, `codex` ← `assembly` ← `net` ← `cpa`, `storage` ← `service` ← `web` ← `cli`.
- `catalog`, `sources`, `additions`, `codex` and `assembly` do no I/O and never read the clock. Decisions are pure functions; effects live elsewhere.
- Litestar stays in `web`, Granian in `cli`, aiohttp in `net`.
- `__init__.py` holds only a docstring.
- No interfaces, registries or layers without a present need.

`tests/test_architecture.py` enforces what a test can.

## Working here

- `uv` manages everything. `uv run prek install` once; `uv run prek run --all-files --hook-stage manual` runs every check CI's `checks` job runs.
- Fix type errors properly. The typing gate rejects blanket suppressions and extra basedpyright settings.
- Name a test after the behaviour it checks. Do not test the libraries, log wording, or the implementation's own steps.
- Test data is synthetic. Never commit any part of the official catalogs: they have no licence (12.3).
- Never log, store or show management keys or account identifiers (12.1, 12.2).
- New source files start with the `AGPL-3.0-or-later` SPDX line.
- Conventional Commits with a DCO sign-off (`git commit -s`), on a branch, through a PR.
- CI follows [`edbfi-ci`](https://github.com/edbfi/edbfi-ci).

## Releasing

Only when the owner asks. Publishing ships it: [gossnab-docker](https://github.com/edbfi/gossnab-docker) builds an image from the new release.

1. A PR `chore(release): X.Y.Z` sets the version with `uv version X.Y.Z`. Merge it and wait for `ci-ok` on `main`.
2. Run `live.yml` by hand on that commit. `contract` must pass; read what `agreement` reports.
3. `git ls-remote --tags origin X.Y.Z` must print nothing. A published tag is never moved.
4. `gh release create X.Y.Z --title vX.Y.Z --target <commit> --generate-notes`. The tag has no `v`, or the image is not built.
5. Run `call-update` in `gossnab-docker` by hand, because GitHub skips many scheduled runs.
