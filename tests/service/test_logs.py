# SPDX-License-Identifier: AGPL-3.0-or-later
import logging
from logging.config import dictConfig
lazy from collections.abc import Generator
lazy from pathlib import Path

import msgspec
import pytest

from gossnab.config.settings import Log
from gossnab.service.logs import FILE, TRACE, log_file, logging_config

LEVELS = ["trace", "debug", "info", "warn", "error", "critical"]
logger = logging.getLogger("gossnab.example")


@pytest.fixture(autouse=True)
def restored() -> Generator[None]:
    root, own = logging.getLogger(), logging.getLogger("gossnab")
    before = root.handlers[:], root.level, own.level
    yield
    root.handlers[:] = before[0]
    root.setLevel(before[1])
    own.setLevel(before[2])


def write(log: Log, directory: Path, messages: int = 1) -> list[Path]:
    """Log these messages at every level, and return the files, the current one first."""
    dictConfig(logging_config(log))
    with log_file(log, directory):
        for _ in range(messages):
            for name in LEVELS:
                number = TRACE if name == "trace" else logging.getLevelNamesMapping()[name.upper()]
                logger.log(number, "at %s %s", name, "x" * 1000)
    return sorted((directory / FILE).parent.glob("*"))


@pytest.mark.parametrize("level", LEVELS)
def test_a_level_includes_all_that_are_more_severe(level: str, tmp_path: Path) -> None:
    [file] = write(msgspec.convert({"level": level}, Log), tmp_path)
    logged = [line.split(" at ")[1].split()[0] for line in file.read_text().splitlines()]
    assert logged == LEVELS[LEVELS.index(level) :]


def test_old_files_are_deleted(tmp_path: Path) -> None:
    files = write(Log(), tmp_path, messages=1500)
    assert [file.name for file in files] == [f"gossnab.log{end}" for end in ("", ".1", ".2")]
    assert all(file.stat().st_size <= 1_000_000 for file in files)


def test_without_rotation_another_tool_may_move_the_file(tmp_path: Path) -> None:
    log = Log(rotate=False)
    dictConfig(logging_config(log))
    with log_file(log, tmp_path):
        logger.info("first")
        _ = (tmp_path / FILE).rename(tmp_path / "moved")
        logger.info("second")
    assert "second" in (tmp_path / FILE).read_text()
    assert "second" not in (tmp_path / "moved").read_text()


def test_the_file_can_be_switched_off(tmp_path: Path) -> None:
    assert not write(Log(file=False), tmp_path)


def test_logging_goes_on_without_a_usable_file(tmp_path: Path) -> None:
    _ = (tmp_path / FILE.parent).write_text("in the way")
    with log_file(Log(), tmp_path):
        logger.info("still running")


def test_libraries_do_not_log_details(tmp_path: Path) -> None:
    log = Log(level="trace")
    dictConfig(logging_config(log))
    with log_file(log, tmp_path):
        logging.getLogger("aiohttp").debug("detail")
    assert not (tmp_path / FILE).read_text()


@pytest.mark.skipif(not Path("/dev/full").exists(), reason="needs a device that is always full")
def test_a_full_disk_does_not_print_the_arguments(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / FILE).parent.mkdir()
    (tmp_path / FILE).symlink_to("/dev/full")
    with log_file(Log(rotate=False), tmp_path):
        logger.warning("%(status)d", {"status": 404, "path": "/someone@example.com"})
    assert "someone" not in capsys.readouterr().err


def test_the_error_that_ends_the_service_is_in_the_file(tmp_path: Path) -> None:
    with pytest.raises(ZeroDivisionError), log_file(Log(), tmp_path):
        _ = 1 / 0
    assert "ZeroDivisionError" in (tmp_path / FILE).read_text()
