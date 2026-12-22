# Agent instructions

Gossnab serves CLIProxyAPI's model catalogs with newly released models added. [docs/specification.md](docs/specification.md) is the source of truth: read the sections you touch, and name the requirement IDs you implement in the PR. A change in behaviour updates the specification in the same PR.

## Structure

Section 15.3 of the specification has the full rules and the package table. In short:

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
- Name a test after the requirement it checks. Do not test the libraries, log wording, or the implementation's own steps.
- Test data is synthetic. Never commit any part of the official catalogs: they have no licence (12.3).
- Never log, store or show management keys or account identifiers (12.1, 12.2).
- New source files start with the `AGPL-3.0-or-later` SPDX line.
- Conventional Commits with a DCO sign-off (`git commit -s`), on a branch, through a PR.
- CI follows [`edbfi-ci`](https://github.com/edbfi/edbfi-ci). Its rules win over the specification when they differ.
