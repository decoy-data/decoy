"""AT-H0: the cells every `HostAdapter` must pass.

A test module subclasses `HostContract` and gives an `adapter` fixture over an empty release.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from packaging_tools.verified_install import StepFailed

VERSION = "1.0.0"


def _file(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _conflict(call, *args: object) -> None:
    with pytest.raises(StepFailed) as caught:
        call(*args)
    assert caught.value.args == ("publish_release_conflict",)


class HostContract:
    def test_an_empty_release_lists_nothing_and_is_not_sealed(self, adapter) -> None:
        assert adapter.list(VERSION) == {}
        assert adapter.sealed(VERSION) is False

    def test_a_draft_file_is_listed_with_its_digest_and_read_back(self, adapter, tmp_path) -> None:
        adapter.put_new(VERSION, "a", _file(tmp_path, "one", b"bytes"))
        assert adapter.list(VERSION) == {"a": hashlib.sha256(b"bytes").hexdigest()}
        assert adapter.read_origin(VERSION, "a") == b"bytes"
        assert adapter.sealed(VERSION) is False

    @pytest.mark.parametrize("second", [b"bytes", b"other"], ids=["same", "changed"])
    def test_a_put_is_create_only(self, adapter, tmp_path, second: bytes) -> None:
        adapter.put_new(VERSION, "a", _file(tmp_path, "one", b"bytes"))
        _conflict(adapter.put_new, VERSION, "a", _file(tmp_path, "two", second))
        assert adapter.read_origin(VERSION, "a") == b"bytes"

    def test_a_release_seals_once_and_then_takes_nothing(self, adapter, tmp_path) -> None:
        adapter.put_new(VERSION, "a", _file(tmp_path, "one", b"bytes"))
        adapter.seal(VERSION)
        assert adapter.sealed(VERSION) is True
        _conflict(adapter.seal, VERSION)
        _conflict(adapter.put_new, VERSION, "b", _file(tmp_path, "two", b"late"))
        assert set(adapter.list(VERSION)) == {"a"}

    def test_versions_do_not_share_files(self, adapter, tmp_path) -> None:
        adapter.put_new(VERSION, "a", _file(tmp_path, "one", b"bytes"))
        adapter.seal(VERSION)
        assert adapter.list("1.0.1") == {}
        assert adapter.sealed("1.0.1") is False
