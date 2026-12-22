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

CLIProxyAPI reads the catalogs at its start and every three hours. <http://127.0.0.1:8318/status> shows what was added and why. `uv run gossnab check` prints the same without starting the service, except for Codex models. For Docker, see [gossnab-docker](https://github.com/edbfi/gossnab-docker).

## How it works

Gossnab copies the official catalogs and adds what they lack. Here, `gemini-5` and `gpt-7` are already out, but not official yet:

```mermaid
flowchart LR
    official["<b>Official catalogs</b><br/>gemini-4<br/>gpt-6"]
    metadata["<b>models.dev</b><br/>gemini-4<br/>gemini-5"]
    accounts["<b>Codex accounts</b><br/>gpt-6<br/>gpt-7"]

    subgraph gossnab["Gossnab"]
        missing{"Official<br/>already?"}
        checks{"Data complete<br/>and certain?"}
        served["<b>Served catalogs</b><br/>gemini-4<br/>gpt-6<br/>+ gemini-5<br/>+ gpt-7"]
    end

    skipped["Nothing to add"]
    reported["Left out,<br/>reason in /status"]
    cpa["<b>CLIProxyAPI</b>"]

    official -- "unchanged" --> served
    metadata --> missing
    accounts --> missing
    missing -- "yes" --> skipped
    missing -- "no" --> checks
    checks -- "no" --> reported
    checks -- "yes" --> served
    served --> cpa
```

- **Official wins.** Once a model's official entry arrives, Gossnab drops its own.
- **Codex models depend on your plan,** so they are added only if your own accounts have them. This needs a [management key](#with-a-management-key).
- **Failures are harmless.** If a source is down, Gossnab serves what it had. Added Codex models are withdrawn after a day in which CLIProxyAPI, or an account of that plan that is not paused, gave no valid answer. If Gossnab is down, CLIProxyAPI keeps the catalogs it has.

## With a management key

Gossnab works without any key. With access to CLIProxyAPI's management API it also adds new **Codex** models, and changes arrive within seconds instead of hours:

```toml
[cpa]
url = "http://127.0.0.1:8317"
key_file = "/path/to/cpa_key"
```

Pass the file with `uv run gossnab serve --config gossnab.toml`. The variables `GOSSNAB_CPA_URL` and `GOSSNAB_CPA_KEY_FILE` can replace it. If CLIProxyAPI runs on another host or in another container, it must allow remote management.

- **The key gives full control of CLIProxyAPI.** Keep it in a file that only Gossnab can read. Gossnab never logs or shows it, and stops calling after it is rejected.
- **Codex:** every three hours, CLIProxyAPI sends one read-only request per connected account to ask for its models. A restart does not make it ask sooner. Accounts that CLIProxyAPI has paused, for example after a rate limit, are left alone; the others of the plan then keep its models, but new ones wait. If an account stays paused, sign in again or remove it. Gossnab never sees a token and stores nothing that names an account. After a change of plan, sign in to CLIProxyAPI again, or the account may count for its old plan. `[codex]` with `enabled = false` switches this off.

If something does not arrive, look at `/status`.

## Logs

Gossnab logs to standard error and to `logs/gossnab.log` in its data directory. It keeps three files of about 1 MB each. These are the defaults:

```toml
[log]
level = "info"      # trace, debug, info, warn, error or critical
format = "text"     # or "json"
file = true
rotate = true       # false leaves rotation to a tool such as logrotate
max_megabytes = 1
files = 3
```

`GOSSNAB_LOG_LEVEL` sets `level`. `GOSSNAB_LOG_FILE` and `GOSSNAB_LOG_ROTATE` set `file` and `rotate` to `true` or `false`. Messages of the web server's main process only go to standard error.

## Credits

Model metadata comes from [models.dev](https://models.dev) (MIT).

## License

[AGPL-3.0-or-later](LICENSE).
