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

CLIProxyAPI reads the catalogs at its start and every three hours. <http://127.0.0.1:8318/status> shows what was added and why. `uv run gossnab check` checks the current public sources without starting the service. It has no local removal history or Codex account data. For Docker, see [gossnab-docker](https://github.com/edbfi/gossnab-docker).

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

## When the catalogs disagree

For sections populated from models.dev, Gossnab remembers which IDs the primary official catalog removes. A missing ID on a mirror stays provisional until the primary responds. A confirmed withdrawal blocks automatic additions under the plain ID and all its dated and `-latest` aliases in that section (`previously_official` in `/status`). An official return always wins. History starts with the first primary catalog or a snapshot saved by a previous version. Gossnab also knows about [an earlier Gemini withdrawal](https://github.com/router-for-me/models/commit/8cb10f661b04706339ed84b76d4e81e84841a885).

If a section exceeds 262,144 characters of removed IDs, automatic additions there stop with `history_full`. This persists across restarts. To reset it, stop Gossnab, move `official-general.json` out of the data directory and restart Gossnab when the primary is reachable. This also clears the cached general catalog, holds and local withdrawal history for **all** sections. Use `exclude` to preserve any withdrawals you still need.

Automatic additions skip explicit non-chat model types. An unexpected Anthropic ID raises `claude_id_pattern`. Check the model, then add it manually or put the ID in `exclude` under `[sections.claude]` to clear the warning. The notes `thinking_partial` and `thinking_unknown` flag incomplete or missing reasoning settings. The [weekly checks](https://github.com/edbfi/gossnab/actions/workflows/live.yml) hide official entries one at a time to see what Gossnab would add, compare capabilities, and report unfamiliar fields and documented Claude search support. These observations never change served catalogs.

For a model you have verified, you can bypass automatic selection while keeping the limits and reasoning settings derived from metadata. This example uses a fictional ID.

```toml
[[models]]
section = "claude"
id = "nova-example"
from = "anthropic"
web_search = true
```

Set `web_search` to `false` for explicitly unsupported search or omit it for unknown support. With a full `entry`, use `entry.native_capabilities.web_search`. This declares a capability for one model in one section. CPA decides what clients see and which tools it can run.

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
