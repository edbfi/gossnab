# Agent instructions

Gossnab serves CLIProxyAPI's (CPA's) model catalogs with newly released models added. The README shows how it works; the code and its tests define the details.

## Rules

- Official entries are never changed. When in doubt, leave a model out and report why in `/status`.
- Never log, store or show management keys or anything that identifies an account.
- CPA blocks an address after five failed logins, and providers limit accounts. Reach CPA only through `cpa/client.py`, and add no request without a reason to need it.
- Never commit any part of the official catalogs: they have no licence. Test data is synthetic.

## Structure

- Imports go one way: `catalog` ← `config` ← `sources` ← `additions`, `codex` ← `assembly` ← `net` ← `cpa`, `storage` ← `service` ← `web` ← `cli`.
- `catalog`, `sources`, `additions`, `codex` and `assembly` are pure: no I/O, no clock.
- One responsibility per module, stated in its docstring. No vague names such as `utils`, no file over 500 lines, no abstraction without a present need.

`tests/test_architecture.py` enforces most of this.

## Working here

- Run `uv run prek install` once. `uv run prek run --all-files --hook-stage manual` runs what CI runs.
- Fix type errors properly; blanket suppressions are rejected.
- Test behaviour, not libraries, log wording or internal steps.
- New source files start with the SPDX line of the others.
- Conventional Commits, signed off (`git commit -s`), through a PR. CI follows [`edbfi-ci`](https://github.com/edbfi/edbfi-ci).

## Releasing

Only when the owner asks: publishing a release ships a Docker image.

1. Set the version with `uv version X.Y.Z` in a PR, merge it, and wait for `ci-ok` on `main`.
2. Run `live.yml` while that commit is the newest on `main`, and check that the run used it. `contract` must pass.
3. Check that the tag is new: `git ls-remote --tags origin X.Y.Z` prints nothing.
4. `gh release create X.Y.Z --title vX.Y.Z --target <commit> --generate-notes`. The tag has no `v` and is never moved; fix a mistake with a new version.
5. Run `call-update` in [`gossnab-docker`](https://github.com/edbfi/gossnab-docker).
