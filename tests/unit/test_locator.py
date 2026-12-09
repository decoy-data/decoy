"""`Locator` prints as the safe form and cannot reach a reader without `.raw` or `.path`."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from decoy.safe_url import Locator

RAW = "s3://user:DECOY_SECRET@host/scan.json"


def test_every_text_form_hides_the_password() -> None:
    loc = Locator(RAW)

    for text in (str(loc), repr(loc), f"{loc}", f"{loc:>40}", "%s" % loc, format(loc)):
        assert "DECOY_SECRET" not in text
        assert "host" in text


def test_it_does_not_pass_as_a_path_or_json() -> None:
    loc = Locator(RAW)

    with pytest.raises(TypeError):
        Path(loc)  # type: ignore[call-overload]
    with pytest.raises(TypeError):
        io.open(loc)  # type: ignore[call-overload]
    with pytest.raises(TypeError):
        json.dumps(loc)


def test_raw_path_name_and_stdin() -> None:
    assert Locator("dir/scan.json").raw == "dir/scan.json"
    assert Locator("dir/scan.json").path == Path("dir/scan.json")
    assert Locator("dir/scan.json").name == "scan.json"
    assert Locator("-").is_stdin
    assert not Locator("dir/-").is_stdin
