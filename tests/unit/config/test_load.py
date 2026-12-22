# SPDX-License-Identifier: AGPL-3.0-or-later
import datetime
from pathlib import Path

import pytest

from gossnab.config.load import SettingsError, load_settings

URL = "http://cpa:8317"


@pytest.fixture
def config(tmp_path: Path) -> Path:
    return tmp_path / "gossnab.toml"


def test_cfg_1_environment_wins_over_file_over_defaults(config: Path) -> None:
    _ = config.write_text('[server]\nhost = "::1"\nport = 1\n[codex]\nenabled = true\n')
    settings = load_settings(
        {
            "GOSSNAB_CONFIG": str(config),
            "GOSSNAB_PORT": "9000",
            "GOSSNAB_DATA_DIR": "/data",
            "GOSSNAB_CODEX_ENABLED": "false",
        }
    )
    assert (settings.server.host, settings.server.port) == ("::1", 9000)
    assert settings.storage.directory == Path("/data")
    assert not settings.codex.enabled
    assert settings.sections.automatic["gemini"].released_after == datetime.date(2026, 10, 1)
    assert settings.cpa is None


@pytest.mark.parametrize(
    ("text", "environ", "key"),
    [
        ("[server]\nprot = 1", {}, "server.prot"),
        ("server = 1", {}, "server"),
        ("[server]\nport = '1'", {}, "server.port"),
        ("[server]\nhost = 'localhost'", {}, "server.host"),
        ("[server]\nhost = '::1%lo'", {}, "server.host"),
        ("[server]\nsource_url = 'https:///repository'", {}, "server.source_url"),
        ("[server]\nsource_url = 'https://user:token@x/fork'", {}, "server.source_url"),
        ("[sections]\ngemini = 1", {}, "sections.gemini"),
        (
            "[sections.gemini]\nreleased_after = '2026-10-01'",
            {},
            "sections.gemini.released_after",
        ),
        ("[server]\nsource_url = 'https://x/>'", {}, "server.source_url"),
        ("[storage]\ndirectory = ''", {}, "storage.directory"),
        ("[sections.google-ultra]\nenabled = 1", {}, "sections.google-ultra.enabled"),
        ("[sections.codex-pro]\nenabled = false", {}, "sections.codex-pro.enabled"),
        ("", {"GOSSNAB_CPA_KEY": "k"}, "cpa.url"),
        ("[sections.antigravity]", {}, "sections.antigravity"),
        ("[servr]", {}, "servr"),
        ("[codex]\nclient_version = '1.2.3-beta'", {}, "codex.client_version"),
        ("", {"GOSSNAB_PORT": "70000"}, "GOSSNAB_PORT"),
        ("", {"GOSSNAB_PORT": "http"}, "GOSSNAB_PORT"),
        ("", {"GOSSNAB_CODEX_ENABLED": "maybe"}, "GOSSNAB_CODEX_ENABLED"),
    ],
)
def test_cfg_2_errors_name_the_key(
    config: Path, text: str, environ: dict[str, str], key: str
) -> None:
    _ = config.write_text(text)
    with pytest.raises(SettingsError, match=rf"^{key}: "):
        _ = load_settings({"GOSSNAB_CONFIG": str(config), **environ})


def test_cfg_3_and_4_a_key_never_appears_in_messages(config: Path) -> None:
    _ = config.write_text(f'[cpa]\nurl = "{URL}"\nkey = "hunter2"')
    with pytest.raises(SettingsError) as error:
        _ = load_settings({"GOSSNAB_CONFIG": str(config)})
    assert str(error.value).startswith("cpa.key: ")
    settings = load_settings({"GOSSNAB_CPA_URL": URL, "GOSSNAB_CPA_KEY": "hunter2\n"})
    assert settings.cpa is not None
    assert settings.cpa.key is not None
    assert settings.cpa.key.reveal() == "hunter2"
    assert "hunter2" not in f"{error.value}{settings}"


@pytest.mark.parametrize(
    "environ",
    [
        {"GOSSNAB_CPA_URL": URL},
        {"GOSSNAB_CPA_KEY": "k"},
        {"GOSSNAB_CPA_KEY_FILE": "/key"},
        {"GOSSNAB_CPA_URL": URL, "GOSSNAB_CPA_KEY": "k", "GOSSNAB_CPA_KEY_FILE": "/key"},
        {"GOSSNAB_CPA_URL": URL, "GOSSNAB_CPA_KEY": ""},
        {"GOSSNAB_CPA_URL": URL, "GOSSNAB_CPA_KEY": "a\nb"},
        {"GOSSNAB_CPA_URL": URL, "GOSSNAB_CPA_KEY": "a\n\n"},
        {"GOSSNAB_CONFIG": ""},
    ],
)
def test_cfg_3_and_4_unusable_values(environ: dict[str, str]) -> None:
    with pytest.raises(SettingsError):
        _ = load_settings(environ)


@pytest.mark.parametrize("state_home", ["", "relative", None])
def test_cfg_8_default_directory(state_home: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", "/home/someone")
    environ = {} if state_home is None else {"XDG_STATE_HOME": state_home}
    assert load_settings(environ).storage.directory == Path("/home/someone/.local/state/gossnab")
    assert load_settings({"XDG_STATE_HOME": "/s"}).storage.directory == Path("/s/gossnab")
    monkeypatch.setenv("HOME", "relative")
    with pytest.raises(SettingsError, match=r"^storage\.directory: "):
        _ = load_settings({})
