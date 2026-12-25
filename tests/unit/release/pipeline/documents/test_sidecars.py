"""One helper pairs a file's `.sig` with its `.sshsig`, for the release set and for the channel."""

from __future__ import annotations

from pathlib import Path

from packaging_tools import candidate, sign_release
from tests.unit.release._sign_fixture import build_run


def _spy(monkeypatch) -> list[tuple[str, bool]]:
    seen: list[tuple[str, bool]] = []
    real = sign_release.sign_pair

    def spy(path, key, *, raw: bool = True) -> None:
        seen.append((Path(path).name, raw))
        real(path, key, raw=raw)

    monkeypatch.setattr(sign_release, "sign_pair", spy)
    return seen


def test_every_signature_of_a_set_goes_through_the_one_helper(
    release_pins, tmp_path, monkeypatch
) -> None:
    run = build_run(tmp_path, release_pins, monkeypatch)
    seen = _spy(monkeypatch)
    out = run.sign()
    paired = sorted(p.name.removesuffix(".sshsig") for p in out.glob("*.sshsig"))
    assert sorted(name for name, _ in seen) == paired
    bundles = {p.name for p in out.glob("*.tar.gz")}
    # A bundle already has its raw signature, so it gets the SSHSIG only.
    assert bundles and {name for name, raw in seen if not raw} == bundles
    assert (candidate.CANDIDATE_NAME, True) in seen


def test_the_channel_sidecars_use_the_same_helper(release_pins, tmp_path, monkeypatch) -> None:
    seen = _spy(monkeypatch)
    path = tmp_path / "version.json"
    path.write_bytes(b"{}")
    sign_release.write_sidecars(path, release_pins.k1)
    assert seen == [("version.json", True)]
    assert sorted(p.name for p in tmp_path.glob("version.json*")) == [
        "version.json",
        "version.json.sha256",
        "version.json.sig",
        "version.json.sshsig",
    ]
