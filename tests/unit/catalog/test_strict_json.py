# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from gossnab.catalog.strict_json import MAX_BYTES, MAX_DEPTH, decode


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b'{"a": "\xff"}', "utf-8"),
        (b'\xef\xbb\xbf{"a": 1}', r"."),  # CPA refuses a byte order mark
        (rb'{"a": "\ud800"}', r"."),
        (b'{"a": 1, "a": 1}', "duplicate key"),
        (b'{"x": [{"b": {"a": 1, "\\u0061": 2}}]}', "duplicate key"),
        (b'{"a": NaN}', r"."),
        (b'{"a": [Infinity]}', r"."),
        (b'{"a": -Infinity}', r"."),
        (b"", r"."),
        (b'{"a": 1} x', r"."),
        (b'{"a": 1,}', r"."),
        (b'{"a": 01}', r"."),
        (b"<html></html>", r"."),
        (b" " * MAX_BYTES + b"1", "8 MiB"),
    ],
)
def test_src_7_rejects(data: bytes, reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        _ = decode(data, number=str)


@pytest.mark.parametrize(("start", "end"), [(b"[", b"]"), (b'{"a":', b"}")])
def test_src_7_depth_ends_where_it_does_for_cpa(start: bytes, end: bytes) -> None:
    def nested(depth: int) -> bytes:
        return start * depth + b'"]}[{\\"["' + end * depth

    _ = decode(nested(MAX_DEPTH), number=str)
    for depth in (MAX_DEPTH + 1, MAX_BYTES // len(start + end) - 10):
        with pytest.raises(ValueError, match="nested too deeply"):
            _ = decode(nested(depth), number=str)
