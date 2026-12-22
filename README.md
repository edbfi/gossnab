<p align="center">
  <img src="assets/gossnab-logo.svg" alt="Gossnab logo" width="160" height="160">
</p>

<h1 align="center">Gossnab</h1>

<p align="center">
  <strong>New models for CLIProxyAPI, before its catalogs list them</strong>
</p>

<p align="center">
  <a href="https://github.com/edbfi/gossnab/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0--or--later-blue?style=flat" alt="License: AGPL-3.0-or-later"></a>
  <a href="https://github.com/python/cpython" title="CPython source"><img src="https://img.shields.io/badge/Python-3776AB?style=flat&amp;logo=python&amp;logoColor=white" alt="Python"></a>
  <a href="https://github.com/litestar-org/litestar" title="Litestar source"><img src="https://img.shields.io/badge/Litestar-3D4451?style=flat" alt="Litestar"></a>
  <a href="https://github.com/emmett-framework/granian" title="Granian source"><img src="https://img.shields.io/badge/Granian-2094F3?style=flat" alt="Granian"></a>
  <a href="https://github.com/edbfi/gossnab/actions/workflows/ci.yml?query=branch%3Amain"><img src="https://img.shields.io/github/actions/workflow/status/edbfi/gossnab/ci.yml?branch=main&amp;event=push&amp;label=CI&amp;style=flat" alt="CI on main"></a>
</p>

Gossnab is a small self-hosted service that [CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) reads instead of its official model catalogs. It serves those catalogs plus entries for models that are released but not listed yet. Once the official entry arrives, Gossnab's own disappears.

**Under development:** it adds new Claude, Gemini, AI Studio, Vertex, Google AI Ultra and Copilot models. Codex models come next; see the [specification](docs/specification.md).

## Quick start

Requires [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/edbfi/gossnab
cd gossnab
uv run gossnab serve
```

Then point CLIProxyAPI at it:

```yaml
models:
  catalog: http://127.0.0.1:8318/models.json
  codex-catalog: http://127.0.0.1:8318/codex_client_models.json
```

CLIProxyAPI reads the catalogs at its start and every three hours, or [at once](#immediate-reloads) if Gossnab may ask it to. <http://127.0.0.1:8318/status> shows what was added and why, and `uv run gossnab check` prints the same without starting the service. For Docker, see [gossnab-docker](https://github.com/edbfi/gossnab-docker).

## Immediate reloads

With access to CLIProxyAPI's management API, Gossnab asks it to read the catalogs again as soon as they change:

```toml
[cpa]
url = "http://127.0.0.1:8317"
key_file = "/path/to/cpa_key"
```

Pass this file with `--config`, or set `GOSSNAB_CPA_URL` and `GOSSNAB_CPA_KEY_FILE` instead.

**The management key gives full control of CLIProxyAPI**, which has no restricted key. Keep it in a file that only Gossnab can read, rather than in `GOSSNAB_CPA_KEY`. A changed key file is noticed without a restart; a changed variable is not. If CLIProxyAPI runs on another host or in another container, it must also allow remote management.

Gossnab works without the key. CLIProxyAPI then picks up changes within three hours.

If reloads do not arrive, look at `management` in `/status`. After a rejected key, Gossnab makes no more calls until the key changes, because CLIProxyAPI blocks an address after five failed logins.

## Credits

Model metadata comes from [models.dev](https://models.dev) (MIT).

## License

[AGPL-3.0-or-later](LICENSE).
