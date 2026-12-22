# Gossnab

Gossnab is a small self-hosted service that [CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) reads instead of its official model catalogs. It serves the official catalogs plus entries for models that have been released but not listed yet. When the official entry arrives, Gossnab's entry disappears.

**Under development.** It starts and answers `/health` and `/status`, but serves no catalogs yet. The plan is in [docs/specification.md](docs/specification.md).

```sh
uv sync
uv run gossnab serve
```

## License

[AGPL-3.0-or-later](LICENSE).
