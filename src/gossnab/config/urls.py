# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checks the URLs an operator can configure."""

import re
from ipaddress import IPv6Address, ip_address, ip_network
from urllib.parse import SplitResult, urlsplit

HOST_NAME = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*")
# Resolvers read a dotless number, such as 134744072 or 0x8080808, as an IPv4 address.
NUMBER = re.compile(r"[0-9]+|0x[0-9a-f]*")
PRIVATE_SUFFIXES = (".local", ".lan", ".internal", ".home.arpa")
PRIVATE_NETWORKS = [
    ip_network(network)
    for network in (
        "127.0.0.0/8",
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "100.64.0.0/10",
        "::1/128",
        "fc00::/7",
    )
]


def check_http_url(url: str) -> SplitResult:
    """Split the URL, or raise ValueError with a reason that never quotes any part of it."""
    if not re.fullmatch(r"[!-~]+", url) or re.search(r"[\\<>]", url):
        raise ValueError("contains characters that are not allowed in a URL")
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if "[" in parts.netloc:
            _ = IPv6Address(host)  # Python also accepts names in brackets
        _ = host.encode("idna")  # refuses empty and overlong labels, on which aiohttp fails
        usable = parts.scheme in {"http", "https"} and host and "%" not in host and parts.port != 0
    except ValueError:
        # Python's own message quotes the port, which may be part of a misplaced password.
        parts = usable = None
    if parts is None or not usable:
        raise ValueError("must be http:// or https:// with a valid host and port")
    if "@" in parts.netloc:
        raise ValueError("must not contain a user name or password")
    return parts


def check_cpa_url(url: str) -> str:
    """Return the URL without a trailing slash if it may receive the management key (CFG-5)."""
    parts = check_http_url(url)
    if "?" in url or "#" in url:
        raise ValueError("must not contain a query or a fragment")
    if parts.scheme == "http" and not _is_private(parts.hostname or ""):
        raise ValueError("needs https:// because the host is not on a private network")
    return url.rstrip("/")


def _is_private(host: str) -> bool:
    try:
        address = ip_address(host)
    except ValueError:
        if not HOST_NAME.fullmatch(host):
            return False
        if "." not in host:
            return not NUMBER.fullmatch(host)
        return host.endswith(PRIVATE_SUFFIXES)
    return any(address in network for network in PRIVATE_NETWORKS)
