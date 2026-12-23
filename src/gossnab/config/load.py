# SPDX-License-Identifier: AGPL-3.0-or-later
"""Builds the settings from the file and the environment."""

import re
import tomllib
from datetime import date
from ipaddress import ip_address
from pathlib import Path
from typing import TypeIs
lazy from collections.abc import Callable, Mapping

import msgspec

from gossnab.catalog.sections import AUTOMATIC, CODEX, PROVIDERS
from gossnab.catalog.strict_json import trim
from gossnab.config.keys import parse_key
from gossnab.config.settings import (
    AutomaticSection,
    Codex,
    CodexSection,
    Cpa,
    Log,
    ManualModel,
    Secret,
    Sections,
    Server,
    Settings,
    Storage,
)
from gossnab.config.urls import check_cpa_url, check_http_url

CONFIG_VARIABLE = "GOSSNAB_CONFIG"
KEY_VARIABLE = "GOSSNAB_CPA_KEY"


class SettingsError(Exception):
    """The configuration cannot be used. The message names the key but never shows a secret."""


def load_settings(environ: Mapping[str, str]) -> Settings:
    """Apply the environment over the file over the defaults."""
    path = environ.get(CONFIG_VARIABLE)
    if path == "":
        raise SettingsError(f"{CONFIG_VARIABLE}: must not be empty")
    tables = {} if path is None else _read(Path(path))
    for name in tables:
        if name not in Settings.__struct_fields__:
            raise SettingsError(f"{name}: unknown key")
    if "key" in _table(tables, "cpa"):
        raise SettingsError(
            f"cpa.key: a key in the file is not accepted; use key_file or {KEY_VARIABLE}"
        )
    origins = _override(tables, environ)
    storage = _table(tables, "storage")
    if "directory" not in storage:
        storage["directory"] = _state_directory(environ)
    sections = _sections(_table(tables, "sections"))
    settings = Settings(
        server=_convert(tables, "server", Server, origins),
        storage=_convert(tables, "storage", Storage, origins),
        log=_convert(tables, "log", Log, origins),
        cpa=_convert(tables, "cpa", Cpa, origins) if tables["cpa"] else None,
        codex=_convert(tables, "codex", Codex, origins),
        sections=sections,
        models=_models(tables.get("models", []), sections),
    )
    return _checked(settings, origins)


def _read(path: Path) -> dict[str, object]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise SettingsError(f"{path}: {error.strerror}") from None
    except ValueError as error:  # includes TOMLDecodeError and UnicodeDecodeError
        raise SettingsError(f"{path}: {error}") from None


def _is_array(value: object) -> TypeIs[list[object]]:
    return isinstance(value, list)


def _is_table(value: object) -> TypeIs[dict[str, object]]:
    return isinstance(value, dict)  # TOML keys are always strings


def _table(tables: dict[str, object], name: str, prefix: str = "") -> dict[str, object]:
    table = tables.setdefault(name, {})
    if not _is_table(table):
        raise SettingsError(f"{prefix}{name}: must be a table")
    return table


def _override(tables: dict[str, object], environ: Mapping[str, str]) -> dict[str, str]:
    """Put environment values into the tables; return which variable set which key."""
    variables: dict[str, tuple[str, str, Callable[[str], object]]] = {
        "GOSSNAB_HOST": ("server", "host", str),
        "GOSSNAB_PORT": ("server", "port", _number),
        "GOSSNAB_DATA_DIR": ("storage", "directory", str),
        "GOSSNAB_CPA_URL": ("cpa", "url", str),
        "GOSSNAB_CPA_KEY_FILE": ("cpa", "key_file", str),
        KEY_VARIABLE: ("cpa", "key", parse_key),
        "GOSSNAB_CODEX_ENABLED": ("codex", "enabled", _boolean),
        "GOSSNAB_LOG_LEVEL": ("log", "level", str.lower),
        "GOSSNAB_LOG_FILE": ("log", "file", _boolean),
        "GOSSNAB_LOG_ROTATE": ("log", "rotate", _boolean),
    }
    origins: dict[str, str] = {}
    for variable, (table, key, parse) in variables.items():
        text = environ.get(variable)
        if text is None:
            continue
        try:
            _table(tables, table)[key] = parse(text)
        except ValueError as error:
            raise SettingsError(f"{variable}: {error}") from None
        origins[f"{table}.{key}"] = variable
    return origins


def _number(text: str) -> int:
    if not re.fullmatch(r"[0-9]{1,5}", text):
        raise ValueError("must be a port number")
    return int(text)


def _boolean(text: str) -> bool:
    try:
        return {"true": True, "false": False}[text.lower()]
    except KeyError:
        raise ValueError("must be true or false") from None


def _decode(target: type, value: object) -> object:
    if target is Path and isinstance(value, str) and value:
        return Path(value)
    if target is Secret and isinstance(value, Secret):
        return value
    raise ValueError("Expected a non-empty path")


def _state_directory(environ: Mapping[str, str]) -> str:
    """Follow the XDG rules, which ignore a relative path."""
    configured = Path(environ.get("XDG_STATE_HOME", ""))
    if configured.is_absolute():
        return str(configured / "gossnab")
    try:
        home = Path.home()
    except RuntimeError:
        home = Path()
    if not home.is_absolute():
        raise SettingsError("storage.directory: must be set, as there is no home directory")
    return str(home / ".local" / "state" / "gossnab")


def _convert[T](
    tables: dict[str, object],
    name: str,
    target: type[T],
    origins: Mapping[str, str],
    prefix: str = "",
) -> T:
    try:
        # TOML has its own dates, so a quoted one is a wrong type.
        return msgspec.convert(
            _table(tables, name, prefix), target, builtin_types=(date,), dec_hook=_decode
        )
    except msgspec.ValidationError as error:
        # msgspec writes "problem - at `$.key`".
        problem, _, location = str(error).partition(" - at ")
        key = f"{prefix}{name}{location.strip('`').removeprefix('$')}"
        if field := re.search(r"(?:unknown|required) field `(.+)`", problem):
            key = f"{key}.{field[1]}"
        raise SettingsError(f"{origins.get(key, key)}: {problem}") from None


def _sections(tables: dict[str, object]) -> Sections:
    for name in tables:
        if name not in AUTOMATIC | CODEX:
            raise SettingsError(f"sections.{name}: Gossnab does not add models to this section")
    return Sections(
        automatic={
            name: _convert(tables, name, AutomaticSection, {}, "sections.")
            for name in sorted(AUTOMATIC)
        },
        codex={
            name: _convert(tables, name, CodexSection, {}, "sections.") for name in sorted(CODEX)
        },
    )


def _models(items: object, sections: Sections) -> tuple[ManualModel, ...]:
    if not _is_array(items):
        raise SettingsError("models: must be a list of tables, each under [[models]]")
    models: dict[tuple[str, str], ManualModel] = {}
    for index, item in enumerate(items):
        key = f"models[{index}]"
        model = _convert({key: item}, key, ManualModel, {})
        if problem := _model_problem(model, sections):
            raise SettingsError(f"{key}.{problem}")
        if (model.section, model.id) in models:
            raise SettingsError(f"{key}.id: {model.id!r} is already in {model.section}")
        models[model.section, model.id] = model
    return tuple(models.values())


def _model_problem(model: ManualModel, sections: Sections) -> str | None:
    """Return the key and what is wrong with it."""
    if model.section not in AUTOMATIC | CODEX:
        return "section: Gossnab does not add models to this section"
    if not model.id or model.id != trim(model.id):
        return "id: must not be empty or have spaces around it"
    if model.provider is None and model.entry is None:
        return "from: either from or entry is required"
    if model.provider is not None and model.entry is not None:
        return "from: cannot be combined with entry"
    if model.provider is not None and model.section in CODEX:
        return "from: codex sections need entry, as public metadata does not cover them"
    if model.provider is not None and model.provider not in PROVIDERS:
        return f"from: must be one of {', '.join(PROVIDERS)}"
    if model.entry is not None:
        if model.web_search is not None:
            return "web_search: use entry.native_capabilities.web_search with entry"
        if model.entry.id is not None:
            return "entry.id: belongs beside entry, not in it"
        for limit in ("context_length", "max_completion_tokens"):
            if getattr(model.entry, limit) is None:
                return f"entry.{limit}: is required"
    if model.id in {**sections.automatic, **sections.codex}[model.section].exclude:
        return f"id: {model.id!r} is also in sections.{model.section}.exclude"
    return None


def _checked(settings: Settings, origins: Mapping[str, str]) -> Settings:
    def fail(key: str, problem: object) -> SettingsError:
        return SettingsError(f"{origins.get(key, key)}: {problem}")

    try:
        _ = ip_address(settings.server.host)
    except ValueError:
        raise fail("server.host", "must be an IP address") from None
    if "%" in settings.server.host:
        raise fail("server.host", "must not name a network interface")
    try:
        _ = check_http_url(settings.server.source_url)
    except ValueError as error:
        raise fail("server.source_url", error) from None
    cpa = settings.cpa
    if cpa is None:
        return settings
    if cpa.key is not None and cpa.key_file is not None:
        raise fail("cpa.key_file", f"cannot be combined with {KEY_VARIABLE}")
    if cpa.key is None and cpa.key_file is None:
        raise fail("cpa.url", f"needs cpa.key_file, GOSSNAB_CPA_KEY_FILE or {KEY_VARIABLE}")
    try:
        url = check_cpa_url(cpa.url)
    except ValueError as error:
        raise fail("cpa.url", error) from None
    return msgspec.structs.replace(settings, cpa=msgspec.structs.replace(cpa, url=url))
