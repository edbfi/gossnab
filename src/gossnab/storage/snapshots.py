# SPDX-License-Identifier: AGPL-3.0-or-later
"""The snapshot files: their formats and versions (STO-2)."""

import logging
from typing import Literal
lazy from collections.abc import Callable
lazy from pathlib import Path

import msgspec
from msgspec import Raw, Struct

from gossnab.catalog.client import ClientSnapshot, check_client_catalog
from gossnab.catalog.general import assemble, check_sections, split
from gossnab.codex.evidence import check_evidence
from gossnab.net.fetch import ETAG
from gossnab.sources.models_dev import check_metadata
from gossnab.storage.atomic import replace_file
lazy from gossnab.catalog.holds import GeneralSnapshot
lazy from gossnab.codex.evidence import Evidence
lazy from gossnab.sources.codex_version import CodexVersion
lazy from gossnab.sources.models_dev import MetadataSnapshot
lazy from gossnab.sources.ultra_page import UltraSnapshot

GENERAL = "official-general.json"
CLIENT = "official-client.json"
METADATA = "metadata.json"
ULTRA = "ultra.json"
CODEX = "codex.json"
CODEX_VERSION = "codex-version.json"

logger = logging.getLogger(__name__)


class GeneralFile(Struct, frozen=True, kw_only=True):
    format: Literal[1]
    snapshot: GeneralSnapshot


class ClientFile(Struct, frozen=True, kw_only=True):
    format: Literal[1]
    # A string, because embedded JSON would lose the whitespace around the document.
    document: str
    etag: str | None


class MetadataFile(Struct, frozen=True, kw_only=True):
    format: Literal[1]
    snapshot: MetadataSnapshot


class UltraFile(Struct, frozen=True, kw_only=True):
    format: Literal[1]
    snapshot: UltraSnapshot


class CodexFile(Struct, frozen=True, kw_only=True):
    format: Literal[1]
    evidence: Evidence


class CodexVersionFile(Struct, frozen=True, kw_only=True):
    format: Literal[1]
    snapshot: CodexVersion


def load_general(directory: Path) -> GeneralSnapshot | None:
    """Return the stored snapshot, or None if there is no usable one."""
    file = _load(directory / GENERAL, GeneralFile, _check_general)
    return file and file.snapshot


def save_general(directory: Path, snapshot: GeneralSnapshot) -> None:
    """Store the snapshot, or raise OSError."""
    file = GeneralFile(format=1, snapshot=snapshot)
    replace_file(directory / GENERAL, msgspec.json.encode(file))


def load_client(directory: Path) -> ClientSnapshot | None:
    """Return the stored snapshot, or None if there is no usable one."""
    file = _load(directory / CLIENT, ClientFile, _check_client)
    return file and ClientSnapshot(document=Raw(file.document.encode()), etag=file.etag)


def save_client(directory: Path, snapshot: ClientSnapshot) -> None:
    """Store the snapshot, or raise OSError."""
    document = bytes(snapshot.document).decode()
    file = ClientFile(format=1, document=document, etag=snapshot.etag)
    replace_file(directory / CLIENT, msgspec.json.encode(file))


def load_metadata(directory: Path) -> MetadataSnapshot | None:
    """Return the stored snapshot, or None if there is no usable one."""
    file = _load(directory / METADATA, MetadataFile, _check_metadata)
    return file and file.snapshot


def save_metadata(directory: Path, snapshot: MetadataSnapshot) -> None:
    """Store the snapshot, or raise OSError."""
    file = MetadataFile(format=1, snapshot=snapshot)
    replace_file(directory / METADATA, msgspec.json.encode(file))


def load_ultra(directory: Path) -> UltraSnapshot | None:
    """Return the stored snapshot, or None if there is no usable one."""
    file = _load(directory / ULTRA, UltraFile, lambda _: None)
    return file and file.snapshot


def save_ultra(directory: Path, snapshot: UltraSnapshot) -> None:
    """Store the snapshot, or raise OSError."""
    replace_file(directory / ULTRA, msgspec.json.encode(UltraFile(format=1, snapshot=snapshot)))


def load_codex(directory: Path) -> Evidence | None:
    """Return the stored evidence. Every build judges its templates again (CDX-20)."""
    file = _load(directory / CODEX, CodexFile, lambda f: check_evidence(f.evidence))
    return file and file.evidence


def save_codex(directory: Path, evidence: Evidence) -> None:
    """Store the evidence, or raise OSError."""
    replace_file(directory / CODEX, msgspec.json.encode(CodexFile(format=1, evidence=evidence)))


def load_codex_version(directory: Path) -> CodexVersion | None:
    """Return the stored snapshot, or None if there is no usable one."""
    file = _load(directory / CODEX_VERSION, CodexVersionFile, lambda _: None)
    return file and file.snapshot


def save_codex_version(directory: Path, snapshot: CodexVersion) -> None:
    """Store the snapshot, or raise OSError."""
    file = CodexVersionFile(format=1, snapshot=snapshot)
    replace_file(directory / CODEX_VERSION, msgspec.json.encode(file))


def _check_general(file: GeneralFile) -> None:
    # Reading the document again also finds what only shows in the whole, such as its size.
    check_sections(split(assemble(file.snapshot.sections)))
    _check_etag(file.snapshot.etag)


def _check_client(file: ClientFile) -> None:
    check_client_catalog(file.document.encode())
    _check_etag(file.etag)


def _check_metadata(file: MetadataFile) -> None:
    check_metadata(file.snapshot)
    _check_etag(file.snapshot.etag)


def _check_etag(etag: str | None) -> None:
    if etag is not None and not ETAG.fullmatch(etag):
        raise ValueError("the ETag is malformed")


def _load[T](path: Path, shape: type[T], check: Callable[[T], None]) -> T | None:
    """Return the checked file. One that cannot be used is set aside and counts as absent."""
    try:
        data = path.read_bytes()
        # msgspec does not notice invalid UTF-8 in raw values.
        _ = data.decode()
        file = msgspec.json.decode(data, type=shape)
        check(file)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        logger.warning("Ignoring %s, which cannot be used: %s", path, error)
        _set_aside(path)
        return None
    return file


def _set_aside(path: Path) -> None:
    try:
        _ = path.replace(path.with_name(f"{path.name}.corrupt"))
    except OSError as error:
        logger.warning("Could not rename %s: %s", path, error)
